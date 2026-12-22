"""Rebuild the UnderCover database from data/: uv run -m api.seed"""

from api import db, store


def main() -> None:
    """Rebuild the records and say how many claims they hold."""
    count = db.seed()
    print(f"Seeded {count} claims into {store.where()}")


if __name__ == "__main__":
    main()
