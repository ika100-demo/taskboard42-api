# Project notes

## Tests and the database

The tests need a real Postgres. By default the session fixture `database_url` starts one with
testcontainers, so Docker must be running. To use your own server instead, set
`TEST_DATABASE_URL` to a disposable database: its `tasks` table is dropped before every test.
