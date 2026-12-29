"""Accent-insensitive text search helpers (#1377).

``ILIKE`` does not ignore diacritics, so typing ``rodriguez`` never found
``Rodríguez``. Searches compare ``search_fold(column)`` with
``search_fold(term)`` instead, where ``search_fold`` is a small SQL function
that lower-cases and strips diacritics (``ñ`` folds to ``n`` on both sides,
so ``munoz`` finds ``Muñoz`` and the other way round).

The function is created by migration ``pat_0005`` of the patients module (and,
for databases built with ``create_all`` such as the test suite, by an
``after_create`` hook in this module). It uses PostgreSQL's ``unaccent``
extension when it can be enabled and otherwise a built-in ``translate()``
table, so a restricted database keeps working.
"""

from __future__ import annotations

from sqlalchemy import DDL, ColumnElement, Text, cast, event, func

from app.database import Base

_ESCAPE = "\\"

# Plain SQL, no percent sign and no ``:name`` binds: it is executed verbatim
# both by the migration and by the metadata ``after_create`` hook.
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


def fold_contains(column: ColumnElement, term: str) -> ColumnElement[bool]:
    """Case- and accent-insensitive "column contains term".

    A typed ``%`` or ``_`` stays literal. A ``NULL`` column never matches,
    like ``ILIKE``.
    """
    # unaccent can introduce LIKE metacharacters from fullwidth forms.
    # Escape backslashes first so the escapes added below stay single.
    pattern = func.search_fold(cast(term, Text))
    for char in (_ESCAPE, "%", "_"):
        pattern = func.replace(pattern, char, _ESCAPE + char)
    return func.search_fold(column).contains(pattern, escape=_ESCAPE)


# Databases built with ``create_all`` (tests, throwaway dev databases) get the
# function here; real deployments get it from migration ``pat_0005``.
event.listen(Base.metadata, "after_create", DDL(SEARCH_FOLD_SQL))
