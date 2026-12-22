\echo == targeted SSB structured-dataset grant for super_admin ==
BEGIN;
CREATE TEMP TABLE _snap ON COMMIT DROP AS
    SELECT document_id, role_id FROM document_roles;
DO $$
DECLARE
    inserted int;
    delta int;
    sa_rows int;
    sa_id int;
BEGIN
    SELECT id INTO sa_id FROM roles WHERE name = 'super_admin';
    INSERT INTO document_roles (document_id, role_id)
    SELECT d.id, r.id
    FROM documents d
    JOIN roles r ON r.id = sa_id
    WHERE d.document_key IN (
            'ssb:table:ais-contacts',
            'ssb:table:area-contacts',
            'ssb:table:fixes',
            'ssb:table:map-events',
            'ssb:table:screening-state',
            'ssb:table:ship-sightings',
            'ssb:table:tracked-vessels',
            'ssb:table:vessel-events'
        )
        AND d.deleted_at IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM document_roles dr
            WHERE dr.document_id = d.id AND dr.role_id = r.id
        );
    GET DIAGNOSTICS inserted = ROW_COUNT;
    IF inserted <> 6 THEN
        RAISE EXCEPTION 'expected 6 inserts, got %', inserted;
    END IF;
    SELECT count(*) INTO delta FROM (
        (SELECT document_id, role_id FROM document_roles
         EXCEPT SELECT document_id, role_id FROM _snap)
        UNION ALL
        (SELECT document_id, role_id FROM _snap
         EXCEPT SELECT document_id, role_id FROM document_roles)
    ) x;
    IF delta <> 6 THEN
        RAISE EXCEPTION 'unexpected permission delta %', delta;
    END IF;
    IF EXISTS (
        SELECT 1 FROM document_roles dr
        JOIN documents d ON d.id = dr.document_id
        WHERE d.document_key LIKE 'ssb:table:%'
          AND dr.role_id <> sa_id
          AND NOT EXISTS (
              SELECT 1 FROM _snap s
              WHERE s.document_id = dr.document_id AND s.role_id = dr.role_id
          )
    ) THEN
        RAISE EXCEPTION 'a non-super_admin row was added';
    END IF;
    SELECT count(*) INTO sa_rows
    FROM document_roles dr
    JOIN documents d ON d.id = dr.document_id
    WHERE d.document_key LIKE 'ssb:table:%' AND dr.role_id = sa_id;
    IF sa_rows <> 8 THEN
        RAISE EXCEPTION 'super_admin table-document rows = %, expected 8', sa_rows;
    END IF;
    RAISE NOTICE 'guards passed: 6 rows inserted, super_admin now on 8 table documents';
END $$;
\echo == SSB documents per role after the transaction ==
SELECT r.name, count(DISTINCT d.id) AS ssb_docs
FROM roles r
LEFT JOIN document_roles dr ON dr.role_id = r.id
LEFT JOIN documents d ON d.id = dr.document_id
    AND d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL
GROUP BY r.name
ORDER BY r.name;
COMMIT;
\echo == committed ==
