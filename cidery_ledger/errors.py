"""What can go wrong, by what is to be done about it."""


class LedgerError(Exception):
    pass


class Refused(LedgerError):
    """The ledger (or the Cidery) understood and said no: a closed period, an unknown account, a missing right.
    Sending it again changes nothing; a person or the agent decides."""


class Unavailable(LedgerError):
    """No answer worth acting on: the network, a 5xx, a rejected credential. The run stops; the next one tries again."""


class Setup(LedgerError):
    """This installation is not ready: a setting or the account mapping is missing."""
