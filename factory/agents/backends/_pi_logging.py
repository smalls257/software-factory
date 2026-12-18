"""The PI backend's one logger.

Violation prevented: Black Box. Every PI module logs under the name the single-file backend used, so log
filters, alert rules and caplog assertions keyed on "factory.agents.backends.pi" keep seeing every record.
"""

import logging

logger = logging.getLogger("factory.agents.backends.pi")
