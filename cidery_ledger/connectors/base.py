"""What a ledger connector is. One small class per ledger; everything else (the outbox, the order, the mapping, what
a failure means) is shared. A connector posts journal entries, vendors and customers — never a ledger's own inventory
documents: the Cidery is the only system that holds stock."""
from collections import namedtuple

# What the ledger made (or already had) for an event: its own id, what kind of record that is, and a link to it.
Record = namedtuple("Record", "record_id record_type url")

ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")


class Ledger:
    name = ""          # what is written beside every delivery in the Cidery
    title = ""         # for people

    def __init__(self, settings):
        self.settings = settings

    def check(self):
        """Reach the ledger with the credential. -> {'name', 'currency' (or None), 'warnings': [..], 'problems': [..]}.
        A problem stops a sync; a warning is told to a person."""
        raise NotImplementedError

    def accounts(self):
        """The chart, for the mapping: [{'code', 'name', 'type' (one of ACCOUNT_TYPES or None), 'control': bool}].
        `code` is what the mapping keeps and what a person reads. An empty list: this ledger cannot be asked."""
        raise NotImplementedError

    def upsert_party(self, payload):
        """A party event (supplier -> vendor, customer -> customer), keyed by payload['party']['ref']: made the
        first time, brought up to date after. -> Record"""
        raise NotImplementedError

    def post_journal(self, payload, accounts, premises):
        """A journal event, keyed by payload['key']: sending it twice makes one entry. `accounts` is role -> the
        mapping's account code for every role in the lines; `premises` is the mapping's entry for this event's
        premises (a ledger's subsidiary, location, …) or {}. Amounts are the payload's, untouched. -> Record"""
        raise NotImplementedError

    def reverse_journal(self, payload, original):
        """A reversal event: takes back the entry made for `original` (that event's payload). -> Record"""
        raise NotImplementedError

    def find(self, payload):
        """What the ledger holds for this event, for reconciling, or None when it has nothing.
        party: {'record_id', 'name', 'active'};  journal: {'record_id', 'status', 'total', 'date'} with status one
        of posted, draft, void, reversed and total a decimal string."""
        raise NotImplementedError
