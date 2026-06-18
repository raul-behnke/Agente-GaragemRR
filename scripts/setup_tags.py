"""Cria as 7 tags do agente (idempotente). Rodar 1x na location."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.handoff_service import ensure_required_tags


async def main():
    result = await ensure_required_tags()
    print("Tags na location:")
    for name, tag_id in result.items():
        print(f"  {name}: {tag_id or 'FALHOU'}")
    return 0 if all(result.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
