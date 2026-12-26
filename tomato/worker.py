import asyncio
import logging
import sys

from . import evals, traces
from .db import r


async def trace_loop():
    while True:
        try:
            await traces.drain(block=2000)
        except Exception:
            logging.exception("Trace writer failed")
            await asyncio.sleep(2)


async def eval_loop():
    await traces.ensure_group(evals.STREAM, evals.GROUP)
    while True:
        try:
            batch = await r.xreadgroup(evals.GROUP, "runner", {evals.STREAM: ">"}, count=1, block=2000)
            for entry_id, fields in batch[0][1] if batch else []:
                await evals.run(fields["id"])
                await r.xack(evals.STREAM, evals.GROUP, entry_id)
        except Exception:
            logging.exception("Eval runner failed")
            await asyncio.sleep(2)


async def main(role="all"):
    loops = {"traces": [trace_loop], "evals": [eval_loop], "all": [trace_loop, eval_loop]}[role]
    await asyncio.gather(*(loop() for loop in loops))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
