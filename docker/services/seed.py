"""Seed the records, unless they're there from this build already. Records from an
earlier build are replaced, since the backend refuses them."""

from api import db, seed

if db.version() == db.VERSION:
    print("The records are there already.")
else:
    seed.main()
