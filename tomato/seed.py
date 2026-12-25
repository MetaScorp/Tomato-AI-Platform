import asyncio

from .auth import create_key
from .control import Dataset, Prompt, Team, add_dataset, add_prompt, insert_team
from .db import fetchrow


async def main():
    team = await insert_team(Team(name="refund-agent", routes={"refund": "quality"}))
    team = team or await fetchrow("SELECT * FROM teams WHERE name = 'refund-agent'")
    print(f"AGENT_API_KEY={await create_key(team['id'])}")
    if not await fetchrow("SELECT 1 FROM prompts WHERE name = 'refund-triage'"):
        for template in (
            "Classify the complaint as refund or other.",
            "Reply with exactly one word, refund or other. Missing, spoiled or wrong food means refund.",
        ):
            await add_prompt(Prompt(name="refund-triage", template=template))
        await add_dataset(Dataset(name="complaints", cases=[
            {"input": "My biryani was spoiled", "expected": "refund"},
            {"input": "Half the items were missing", "expected": "refund"},
            {"input": "How do I change my address?", "expected": "other"},
            {"input": "I received someone else's order", "expected": "refund"},
            {"input": "Do you deliver to Indiranagar?", "expected": "other"},
        ]))


if __name__ == "__main__":
    asyncio.run(main())
