"""Author-file fixtures shared by the loader and CLI tests."""

VALID_LOOP = '''\
from factory_sdk import action, agent, loop


@loop(name="demo", description="Smallest loop")
def demo():
    return loop.dag(agent("coder@1"), action("pr@1"))
'''

NO_LOOP = "x = 1\n"
