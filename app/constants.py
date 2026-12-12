from datetime import timedelta
from enum import IntEnum
from uuid import UUID

MAX_RANGE = timedelta(days=31)  # longest from..to a read may cover
DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 1000

BIGINT_MAX = 2**63 - 1  # quantity column

NIL_UUID = UUID(int=0)  # sorts before every other UUID: start of the first page


class EventType(IntEnum):
    """Stored as a 2-byte smallint in usage_event; the API also shows the name.

    Only add new types at the end. Never renumber or remove one: old rows keep their number.
    """

    API_CALL = 1
    STORAGE_GB_HOUR = 2
    COMPUTE_SECOND = 3
    EMAIL_SENT = 4
    SMS_SENT = 5
    WEBHOOK_DELIVERY = 6
    FILE_UPLOAD = 7
    SEARCH_QUERY = 8
    AI_TOKEN = 9
    ACTIVE_USER = 10
