"""Accent- and case-insensitive search function (#1377).

Adds ``search_fold(text)``: lower-case plus diacritics stripped. It uses the
``unaccent`` extension when it can be enabled by the application's database
user and a built-in ``translate()`` table otherwise, so a restricted database
keeps working. The SQL below is a frozen copy of
``app.core.text_search.SEARCH_FOLD_SQL``.
"""

import sqlalchemy as sa

from alembic import op

revision = "pat_0005"
down_revision = "pat_0004"
branch_labels = None
depends_on = None

SEARCH_FOLD_SQL = """
DO $do$
DECLARE
    ext_schema text;
    fold_from text := 'àáâãäåāăąçćĉċčďđèéêëēĕėęěĝğġģĥħìíîïĩīĭįıĵķĺļľłñńņňòóôõöøōŏőŕŗřśŝşšţťŧùúûüũūŭůűųŵýÿŷźżž';
    fold_to text := 'aaaaaaaaacccccddeeeeeeeeegggghhiiiiiiiiijkllllnnnnooooooooorrrsssstttuuuuuuuuuuwyyyzzz';
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS unaccent;
    EXCEPTION WHEN OTHERS THEN
        -- No privilege, or the contrib package is missing: use the fallback.
        NULL;
    END;
    SELECT n.nspname INTO ext_schema
      FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
     WHERE e.extname = 'unaccent';
    IF ext_schema IS NOT NULL THEN
        EXECUTE 'CREATE OR REPLACE FUNCTION search_fold(text) RETURNS text '
            || 'LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $body$ '
            || 'SELECT lower(' || quote_ident(ext_schema) || '.unaccent('
            || quote_literal(quote_ident(ext_schema) || '.unaccent')
            || '::regdictionary, $1)) $body$';
    ELSE
        EXECUTE 'CREATE OR REPLACE FUNCTION search_fold(text) RETURNS text '
            || 'LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $body$ '
            || 'SELECT translate(lower($1), ' || quote_literal(fold_from)
            || ', ' || quote_literal(fold_to) || ') $body$';
    END IF;
END
$do$;
"""


def upgrade():
    op.execute(sa.DDL(SEARCH_FOLD_SQL))


def downgrade():
    # The ``unaccent`` extension, if enabled here, is left in place: other
    # objects may use it and it is harmless on its own.
    op.execute("DROP FUNCTION IF EXISTS search_fold(text)")
