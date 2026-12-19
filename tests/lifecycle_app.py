"""Runs the REAL main.main() with only the Telegram client faked, so process
start-up, the health server, signal handling and shutdown can be tested offline."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


class FakeBot:
    is_connected = True
    async def start(self): print("FAKE bot.start", flush=True)
    async def get_me(self):
        import types; return types.SimpleNamespace(username="fakebot")
    async def set_bot_commands(self, cmds): print(f"FAKE commands={len(cmds)}", flush=True)
    async def stop(self): print("FAKE bot.stop", flush=True)


main.bot = FakeBot()
asyncio.run(main.main())
