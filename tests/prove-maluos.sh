#!/usr/bin/env bash
# End to end against the real applications: a SCRATCH checkout of the Cidery and one of the MaluOS General Ledger, each
# on a scratch database (it refuses any database not named *_dev or *_prove*), each under `php -S`.
#   PROVE_CIDERY_DIR=/path/to/scratch/cidery PROVE_GL_DIR=/path/to/scratch/gl tests/prove-maluos.sh
# The scratch databases are copies of an installation's: the ledger's chart has the accounts the roles suggest, and the
# Cidery has posted receipts (their journals are written here with its backfill).
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
C=${PROVE_CIDERY_DIR:?the scratch Cidery checkout}; G=${PROVE_GL_DIR:?the scratch General Ledger checkout}
v() { grep -m1 -E "^$2=" "$1/config/.env" | cut -d= -f2- | tr -d '"'; }
for d in "$C" "$G"; do case "$(v "$d" DB_NAME)" in *_dev|*_prove*) ;; *) echo "refusing: $d names the database $(v "$d" DB_NAME)" >&2; exit 2;; esac; done
CP=$(v "$C" APP_INTERNAL_PORT); GP=$(v "$G" APP_INTERNAL_PORT)
csql() { PGPASSWORD=$(v "$C" DB_PASSWORD) psql -h 127.0.0.1 -U "$(v "$C" DB_USER)" -d "$(v "$C" DB_NAME)" -At -c "$1" 2>&1; }
gsql() { PGPASSWORD=$(v "$G" DB_PASSWORD) psql -h 127.0.0.1 -U "$(v "$G" DB_USER)" -d "$(v "$G" DB_NAME)" -At -c "$1" 2>&1; }
pass=0; fail=0
check(){ if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1"; [ -f "$T/out" ] && sed 's/^/       | /' "$T/out" | head -12; fi; }
T=$(mktemp -d); export CIDERY_LEDGER_HOME=$T/home; mkdir -p "$CIDERY_LEDGER_HOME"
gl_up() { ( cd "$G" && PHP_CLI_SERVER_WORKERS=2 php -S 127.0.0.1:$GP -t html tests/dev_router.php >>"$T/gl.log" 2>&1 & echo $! > "$T/gl.pid" ); for i in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:$GP/api/v1/health && break; sleep 0.2; done; }
gl_down() { kill "$(cat "$T/gl.pid")" 2>/dev/null; pkill -f "php -S 127.0.0.1:$GP" 2>/dev/null; sleep 0.4; }
for port in $CP $GP; do if curl -s -o /dev/null --max-time 2 http://127.0.0.1:$port/; then echo "refusing: something already answers on 127.0.0.1:$port" >&2; exit 2; fi; done
trap 'pkill -f "php -S 127.0.0.1:$CP" 2>/dev/null; gl_down; rm -rf "$T"' EXIT
( cd "$C" && exec php -S 127.0.0.1:$CP -t html html/_router.php >"$T/cidery.log" 2>&1 ) &
gl_up
sleep 1
CT=$(cd "$C" && php scripts/accounting-token.php mint "prove-maluos" | grep -o 'cidacct_[a-f0-9]*' | head -1)
MEMBER=$(gsql "select id from members where member_kind='human' order by id limit 1")
GT=$(cd "$G" && php bin/mint_application_token.php --application cidery --member "$MEMBER" | grep -o 'glapp_[a-f0-9]*' | head -1)
umask 077; printf 'CIDERY_URL=http://127.0.0.1:%s\nCIDERY_TOKEN=%s\nLEDGER=maluos\nMALUOS_GL_URL=http://127.0.0.1:%s\nMALUOS_GL_TOKEN=%s\n' "$CP" "$CT" "$GP" "$GT" > "$CIDERY_LEDGER_HOME/ledger.env"
L() { "$HERE/bin/cidery-ledger" "$@" >"$T/out" 2>&1; echo $?; }
( cd "$C" && php scripts/accounting-outbox.php backfill >/dev/null 2>&1 )
ev() { csql "select count(*) from app.accounting_events e join app.accounting_event_deliveries d on d.event_id=e.id where $1"; }
PARTIES=$(ev "e.kind='party'"); JOURNALS=$(ev "e.kind='journal'")
V0=$(gsql "select count(*) from vendors"); J0=$(gsql "select count(*) from journal_entries")
echo "   ($PARTIES party events, $JOURNALS journal events; the ledger starts with $V0 vendors, $J0 entries)"
check "there is something to send" "[ $PARTIES -gt 0 ] && [ $JOURNALS -gt 0 ]"

echo "== before the mapping"
rc=$(L check)
check "check reaches both and says the mapping is not approved (exit $rc)" "[ $rc = 1 ] && grep -q 'not approved' $T/out && grep -q '^Cidery ' $T/out && grep -q '^Ledger ' $T/out"
rc=$(L sync)
check "sync sends the parties and holds every journal (exit $rc)" "[ $rc = 1 ] && [ \$(ev \"e.kind='party' and d.status='delivered'\") = $PARTIES ] && [ \$(ev \"e.kind='journal' and d.status='pending' and d.attempts=0\") = $JOURNALS ] && grep -q 'held .*mapping is not approved' $T/out"
check "a vendor the ledger already had under the same reference is not made twice" "[ \$(gsql \"select count(*) from vendors\") -le \$(csql \"select $V0 + count(*) from app.suppliers s where s.gl_vendor_id is null\") ] && [ \$(gsql \"select count(*) from (select lower(name) from vendors where archived_at is null group by 1 having count(*) > 1) d\") = 0 ]"
check "the Cidery knows the ledger's record for each party" "[ \$(ev \"e.kind='party' and (d.ledger <> 'maluos-gl' or d.ledger_record_id is null or d.ledger_record_type not in ('vendor','customer'))\") = 0 ]"
check "no journal reached the ledger" "[ \$(gsql \"select count(*) from journal_entries\") = $J0 ]"

echo "== the mapping"
rc=$(L mapping propose)
check "propose fills every role from the ledger's chart, approving nothing (exit $rc)" "[ $rc = 1 ] && grep -q 'Not approved' $T/out && ! grep -q ' — ' $T/out && [ \$(python3 -c \"import json;print(sum(1 for a in json.load(open('$CIDERY_LEDGER_HOME/mapping.json'))['accounts'].values() if a['how']=='code'))\") = 19 ]"
rc=$(L mapping approve)
check "approving needs a person's name (exit $rc)" "[ $rc = 2 ] && grep -q 'name of the person' $T/out"
rc=$(L mapping set inventory_juice 9999)
check "an account the ledger does not have is refused (exit $rc)" "[ $rc = 2 ] && grep -q 'no account 9999' $T/out"
rc=$(L mapping approve --by "Prover Person")
check "approved by name (exit $rc)" "[ $rc = 0 ] && grep -q 'Approved by Prover Person' $T/out"
rc=$(L check)
check "check is clean (exit $rc)" "[ $rc = 0 ]"

echo "== the journals"
rc=$(L sync --dry-run)
check "a dry run sends nothing (exit $rc)" "[ $rc = 0 ] && grep -q \"would deliver $JOURNALS\" $T/out && [ \$(gsql \"select count(*) from journal_entries\") = $J0 ]"
rc=$(L sync)
check "sync delivers every journal (exit $rc)" "[ $rc = 0 ] && [ \$(ev \"d.status <> 'delivered'\") = 0 ] && [ \$(gsql \"select count(*) from journal_entries where status='posted'\") = $((J0+JOURNALS)) ]"
EA=$(csql "select string_agg(e.amount || '@' || e.occurred_on, ',' order by e.amount, e.occurred_on) from app.accounting_events e where e.kind='journal'")
LA=$(gsql "select string_agg(total_debit || '@' || entry_date, ',' order by total_debit, entry_date) from journal_entries where total_debit = total_credit and id in (select record_id from external_refs where record_type='journal_entry')")
check "each entry is the event's: the amount, the date, balanced" "[ -n \"\$EA\" ] && [ \"\$EA\" = \"\$LA\" ]"
check "the lines went to the mapped accounts (inventory debited, 2050 credited)" "[ \$(gsql \"select count(*) from journal_lines l join accounts a on a.id=l.account_id join journal_entries e on e.id=l.entry_id where (l.credit > 0 and a.code <> '2050') or (l.debit > 0 and a.code not in ('1410','1420','1430','1450'))\") = 0 ]"
check "the Cidery holds each entry's id and link" "[ \$(ev \"e.kind='journal' and (d.ledger_record_type <> 'journal_entry' or d.ledger_record_id !~ '^[0-9]+\$' or d.ledger_url is null)\") = 0 ]"
rc=$(L sync)
check "a second sync has nothing to do (exit $rc)" "[ $rc = 0 ] && grep -q 'delivered 0, failed 0, held 0' $T/out"
KEY=$(csql "select event_key from app.accounting_events where kind='journal' order by id limit 1")
check "sent twice, the ledger still has one entry ($KEY)" "[ \"\$(cd $HERE && python3 -c \"
import sys; from cidery_ledger import config, mapping; from cidery_ledger.outbox import Outbox; from cidery_ledger.connectors import open_ledger
s = config.load(); e = next(x for x in Outbox(s).events(status='delivered', kind='journal')); a, p = mapping.resolve(mapping.load(), e['payload'])
print(str(open_ledger(s).post_journal(e['payload'], a, p).record_id) == e['delivery']['record_id'])\")\" = True ] && [ \$(gsql \"select count(*) from journal_entries\") = $((J0+JOURNALS)) ]"

echo "== a change after approval"
rc=$(L mapping set production_loss 5400)
csql "insert into app.suppliers (name, kind, active) values ('PROVE Held Orchard', 'orchard', true)" >/dev/null
SUP=$(csql "select id from app.suppliers where name='PROVE Held Orchard'")
csql "insert into app.accounting_events (event_key, kind, source_type, source_id, occurred_on, amount, payload) values ('prove:held', 'journal', 'prove', 1, current_date, 10, jsonb_build_object('version',1,'kind','journal','key','prove:held','date',current_date::text,'currency','USD','description','PROVE a journal after the mapping changed','total','10.00','party',jsonb_build_object('type','supplier','ref','supplier:$SUP','name','PROVE Held Orchard'),'lines',jsonb_build_array(jsonb_build_object('role','inventory_juice','debit','10.00','credit','0.00','memo','juice'),jsonb_build_object('role','accounts_payable','debit','0.00','credit','10.00','memo','owed'))))" >/dev/null
rc=$(L sync)
check "the changed mapping holds the journal; the new supplier still goes (exit $rc)" "[ $rc = 1 ] && grep -q 'changed after it was approved' $T/out && [ \$(ev \"e.event_key='prove:held' and d.status='pending'\") = 1 ] && [ \$(gsql \"select count(*) from vendors where name='PROVE Held Orchard'\") = 1 ]"
L mapping set production_loss 5300 >/dev/null; rc=$(L mapping approve --by "Prover Person")
rc=$(L sync)
check "approved again, it posts — the payable's line carrying the vendor (exit $rc)" "[ $rc = 0 ] && [ \$(gsql \"select count(*) from journal_lines l join accounts a on a.id=l.account_id join vendors v on v.id=l.vendor_id where a.code='2000' and v.name='PROVE Held Orchard' and l.credit=10\") = 1 ]"
csql "update app.suppliers set name='PROVE Held Orchard Ltd' where id=$SUP" >/dev/null; rc=$(L sync)
check "a rename in the Cidery renames the ledger's vendor, not a second one" "[ \$(gsql \"select count(*) from vendors where name like 'PROVE Held Orchard%'\") = 1 ] && [ \$(gsql \"select count(*) from vendors where name='PROVE Held Orchard Ltd'\") = 1 ]"

echo "== the ledger refuses"
csql "insert into app.accounting_events (event_key, kind, source_type, source_id, occurred_on, amount, payload) values ('prove:refused', 'journal', 'prove', 2, current_date, 25, jsonb_build_object('version',1,'kind','journal','key','prove:refused','date',current_date::text,'currency','USD','description','PROVE a receivable with no customer','total','25.00','lines',jsonb_build_array(jsonb_build_object('role','accounts_receivable','debit','25.00','credit','0.00','memo','owed to us'),jsonb_build_object('role','sales_revenue','debit','0.00','credit','25.00','memo','sold'))))" >/dev/null
BAD=$(csql "select id from app.accounting_events where event_key='prove:refused'"); JN=$(gsql "select count(*) from journal_entries")
rc=$(L sync)
check "a refusal marks the event failed with the ledger's sentence and makes nothing (exit $rc)" "[ $rc = 1 ] && [ \$(ev \"e.id=$BAD and d.status='failed' and length(d.last_error) > 10\") = 1 ] && [ \$(gsql \"select count(*) from journal_entries\") = $JN ]"
rc=$(L status)
check "status lists it for a decision (exit $rc)" "[ $rc = 1 ] && grep -q 'prove:refused' $T/out && grep -q 'needs a decision' $T/out"
rc=$(L sync)
check "a failed event is not sent again on its own (exit $rc)" "[ $rc = 0 ] && [ \$(ev \"e.id=$BAD and d.attempts=1\") = 1 ]"
rc=$(L requeue $BAD --note "prove: trying again"); rc=$(L sync)
check "requeued, it is tried again and refused again" "[ \$(ev \"e.id=$BAD and d.status='failed' and d.attempts=2\") = 1 ]"
rc=$(L skip $BAD --reason "prove: not a real sale")
check "skipped with a reason: status is clean, the Cidery's log has the decision (exit $rc)" "[ $rc = 0 ] && [ \$(L status) = 0 ] && [ \$(csql \"select count(*) from app.activity_log where entity_type='accounting_event' and entity_id=$BAD\") -ge 3 ]"

echo "== the ledger is away"
csql "insert into app.suppliers (name, kind, active) values ('PROVE Away Farm', 'orchard', true)" >/dev/null
AWAY=$(csql "select max(id) from app.accounting_events")
gl_down; rc=$(L sync)
check "unreachable: the run stops, nothing is marked failed (exit $rc)" "[ $rc = 2 ] && grep -q 'Not reachable' $T/out && [ \$(ev \"e.id=$AWAY and d.status='pending'\") = 1 ]"
gl_up; rc=$(L sync)
check "back again: the next run delivers it (exit $rc)" "[ $rc = 0 ] && [ \$(ev \"e.id=$AWAY and d.status='delivered'\") = 1 ]"
sed -i 's/^MALUOS_GL_TOKEN=.*/MALUOS_GL_TOKEN=glapp_000000000000000000000000000000000000000000000000/' "$CIDERY_LEDGER_HOME/ledger.env"
csql "update app.suppliers set name='PROVE Away Farm Co' where name='PROVE Away Farm'" >/dev/null; rc=$(L sync)
check "a rejected credential stops the run and fails no event (exit $rc)" "[ $rc = 2 ] && [ \$(ev \"d.status='failed'\") = 0 ]"
sed -i "s/^MALUOS_GL_TOKEN=.*/MALUOS_GL_TOKEN=$GT/" "$CIDERY_LEDGER_HOME/ledger.env"; rc=$(L sync)

echo "== reconciling"
rc=$(L reconcile)
check "everything delivered is in the ledger as sent (exit $rc)" "[ $rc = 0 ] && grep -q ': 0 finding' $T/out && grep -q '2050' $T/out"
SENT=$(grep -E '^ +1410 ' $T/out | awk '{gsub(",","",$2); print $2}')
HELD=$(gsql "select to_char(sum(l.debit - l.credit), 'FM999999990.00') from journal_lines l join accounts a on a.id=l.account_id join journal_entries e on e.id=l.entry_id where a.code='1410' and e.status='posted' and e.id in (select record_id from external_refs where record_type='journal_entry')")
check "the per-account net of what was sent matches the ledger's own lines (1410: $SENT)" "[ -n \"\$SENT\" ] && [ \"\$SENT\" = \"\$HELD\" ]"
(cd "$G" && curl -s -o /dev/null -X POST -H "Authorization: Bearer $GT" -H 'Content-Type: application/json' -d "{\"external_ref\":\"$KEY\",\"reason\":\"prove: taken back in the ledger\"}" http://127.0.0.1:$GP/api/v1/journal-entries/reverse)
gsql "update vendors set name='Renamed In The Ledger' where id=(select record_id from external_refs where record_type='vendor' and external_ref='supplier:$SUP')" >/dev/null
rc=$(L reconcile)
check "an entry reversed in the ledger and a vendor renamed there are both found (exit $rc)" "[ $rc = 1 ] && grep -q \"FINDING  $KEY: .* is reversed; it should be posted\" $T/out && grep -q \"Renamed In The Ledger\" $T/out"
check "no PHP errors in either application" "! grep -qiE 'fatal|warning|notice|deprecated' $T/cidery.log $T/gl.log"
echo; echo "$pass passed, $fail failed"; [ $fail = 0 ]
