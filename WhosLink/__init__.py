"""WhosLink —— whos.tv 找片 + whatslink.info 验车"""

from gsuid_core.sv import Plugins

Plugins(
    name="WhosLink",
    force_prefix=[],
    allow_empty_prefix=True,
    priority=6,
)

from . import commands as commands  # noqa: F401, E402
from . import help as help  # noqa: F401, E402
