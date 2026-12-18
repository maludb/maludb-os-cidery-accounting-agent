#!/usr/bin/env bash
# The connectors that need no real ledger, against tests/fake_cidery.py (the outbox) and tests/fake_netsuite.py:
# the file export end to end, and the NetSuite connector's logic and request signing. Nothing outside this directory
# is touched. (The MaluOS connector is proven against the real applications: tests/prove-maluos.sh.)
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
CP=${TEST_CIDERY_PORT:-8461}; NP=${TEST_NETSUITE_PORT:-8462}
pass=0; fail=0
check(){ if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1"; sed 's/^/       | /' "$T/out" | head -14; fi; }
T=$(mktemp -d); PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null; rm -rf "$T"' EXIT
up() { python3 "$HERE/tests/$1" "$2" & PIDS+=($!); for i in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$2/" && break; sleep 0.1; done; }
L() { "$HERE/bin/cidery-ledger" "$@" >"$T/out" 2>&1; echo $?; }
cidery() { kill "${PIDS[@]}" 2>/dev/null; PIDS=(); sleep 0.2; up fake_cidery.py $CP; }
state() { curl -s -H 'Authorization: Bearer cidacct_test' "http://127.0.0.1:$CP/api/v1/accounting/events/$1" | python3 -c "import json,sys; d=json.load(sys.stdin)['event']['delivery']; print(d['status'], d['attempts'], d['record_id'])"; }

echo "== the file export"
cidery; export CIDERY_LEDGER_HOME=$T/export; mkdir -p $CIDERY_LEDGER_HOME
printf 'CIDERY_URL=http://127.0.0.1:%s\nCIDERY_TOKEN=cidacct_test\nLEDGER=export\n' $CP > $CIDERY_LEDGER_HOME/ledger.env
rc=$(L mapping propose)
check "with no chart to ask, the mapping proposes the suggested numbers (exit $rc)" "[ $rc = 1 ] && grep -q 'inventory_juice .* 1430' $T/out && grep -q 'Not approved' $T/out"
rc=$(L mapping approve --by "Test Person"); rc=$(L sync)
check "sync writes everything, the reversal included (exit $rc)" "[ $rc = 0 ] && grep -q 'delivered 7, failed 0, held 0' $T/out"
J=$CIDERY_LEDGER_HOME/export/journals.csv
check "journals.csv: a header and one row per line, to the mapped accounts, amounts as sent" "[ \$(wc -l < $J) = 10 ] && grep -q '^goods_receipt:15,2026-12-16,PO-00009,Test goods_receipt:15,1410,100.25,0.00,' $J && grep -q '^goods_receipt:15,.*,2050,0.00,125.00,' $J"
check "the reversal is the entry turned round" "grep -q '^test:payable:reversal,2026-12-17,test:payable,.*,2000,10.00,0.00,' $J && grep -q '^test:payable:reversal,.*,1430,0.00,10.00,' $J"
check "parties.csv holds each party once, as it now stands" "[ \$(wc -l < $CIDERY_LEDGER_HOME/export/parties.csv) = 3 ] && grep -q '^supplier:4,vendor,Hill Farm Ltd,' $CIDERY_LEDGER_HOME/export/parties.csv"
rc=$(L reconcile)
check "reconcile agrees with the files (exit $rc)" "[ $rc = 0 ] && grep -q ': 0 finding' $T/out"
sed -i 's/Hill Farm Ltd/Someone Else/' $CIDERY_LEDGER_HOME/export/exported.json; rc=$(L reconcile)
check "and notices when they differ (exit $rc)" "[ $rc = 1 ] && grep -q 'Someone Else' $T/out"

echo "== NetSuite (the fake)"
cidery; up fake_netsuite.py $NP; export CIDERY_LEDGER_HOME=$T/netsuite; mkdir -p $CIDERY_LEDGER_HOME
printf 'CIDERY_URL=http://127.0.0.1:%s\nCIDERY_TOKEN=cidacct_test\nLEDGER=netsuite\nNETSUITE_URL=http://127.0.0.1:%s\nNETSUITE_ACCOUNT=tstdrv1\nNETSUITE_CONSUMER_KEY=ck\nNETSUITE_CONSUMER_SECRET=cs\nNETSUITE_TOKEN_ID=tk\nNETSUITE_TOKEN_SECRET=ts\nNETSUITE_CURRENCY=USD\n' $CP $NP > $CIDERY_LEDGER_HOME/ledger.env
ns() { curl -s "http://127.0.0.1:$NP/_log" | python3 -c "import json,sys; d=json.load(sys.stdin); r=d['records']; log=d['log']; print($1)"; }
rc=$(L check)
check "check: signed requests are accepted, the chart is read, the missing subsidiary is noted (exit $rc)" "[ $rc = 1 ] && grep -q 'NetSuite account TSTDRV1 (6 accounts)' $T/out && grep -q 'NETSUITE_SUBSIDIARY is not set' $T/out"
rc=$(L mapping propose)
check "the mapping matches by account number and NetSuite's types (exit $rc)" "grep -q 'production_loss .* 5300 .*Production Loss' $T/out && ! grep -q 'the ledger keeps' $T/out"
rc=$(L mapping premises 1 subsidiary=2 location=7); rc=$(L mapping approve --by "Test Person"); rc=$(L sync)
check "sync: parties and journals go, the closed period is a failure of that one event (exit $rc)" "[ $rc = 1 ] && grep -q 'delivered 6, failed 1, held 0' $T/out && [ \"\$(state 5 | cut -d' ' -f1,2)\" = 'failed 1' ]"
check "the failure carries NetSuite's own sentence" "curl -s -H 'Authorization: Bearer cidacct_test' http://127.0.0.1:$CP/api/v1/accounting/events/5 | grep -q 'The posting period for 2025 is closed'"
check "the vendor is one record, by external id, with the newest name" "[ \"\$(ns \"r['vendor/cidery-supplier-4']['companyName'], sum(1 for k in r if k.startswith('vendor/'))\")\" = 'Hill Farm Ltd 1' ]"
check "the journal: external id, date, the premises' subsidiary and location, accounts by internal id, amounts as sent" "[ \"\$(ns \"(lambda j: (j['tranDate'], j['subsidiary']['id'], [(i['account']['id'], i.get('debit', 0) - i.get('credit', 0), i['location']['id']) for i in j['line']['items']]))(r['journalEntry/cidery-goods_receipt-15'])\")\" = \"('2026-12-16', '2', [('101', 100.25, '7'), ('102', 24.75, '7'), ('202', -125.0, '7')])\" ]"
check "a payable's line names the vendor; the reversal sets the entry's reversal date" "[ \"\$(ns \"(lambda j: (j['line']['items'][1]['entity']['id'] == r['vendor/cidery-supplier-4']['id'], 'entity' in j['line']['items'][0], j.get('reversalDate')))(r['journalEntry/cidery-test-payable'])\")\" = \"(True, False, '2026-12-17')\" ]"
check "nothing but journals, vendors and customers was asked of NetSuite" "[ \"\$(ns \"sorted({p.split('/')[5] for m, p in log if '/record/' in p})\")\" = \"['customer', 'journalEntry', 'vendor']\" ]"
N=$(ns "len(r)"); rc=$(L requeue 5 --note test); rc=$(L sync)
check "nothing is made twice by another pass" "[ \"\$(ns 'len(r)')\" = $N ] && [ \"\$(state 5 | cut -d' ' -f1,2)\" = 'failed 2' ]"
rc=$(L reconcile)
check "reconcile: what was delivered is there; the failure still waits (exit $rc)" "[ $rc = 1 ] && grep -q ': 0 finding' $T/out && grep -q '1 failed' $T/out"
sed -i 's/^NETSUITE_TOKEN_SECRET=.*/NETSUITE_TOKEN_SECRET=wrong/' $CIDERY_LEDGER_HOME/ledger.env; rc=$(L requeue 5); rc=$(L sync)
check "a wrong secret is an outage, not the event's failure (exit $rc)" "[ $rc = 2 ] && grep -q 'Not reachable' $T/out"
echo; echo "$pass passed, $fail failed"; [ $fail = 0 ]
