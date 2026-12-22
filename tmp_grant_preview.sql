\echo == PREVIEW ONLY: the transaction is rolled back ==
BEGIN;
INSERT INTO document_roles (document_id, role_id)
SELECT d.id, r.id
FROM documents d
JOIN roles r ON r.name = 'super_admin'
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
\echo == super_admin rows on the eight table documents after the insert ==
SELECT d.document_key, r.name
FROM document_roles dr
JOIN documents d ON d.id = dr.document_id
JOIN roles r ON r.id = dr.role_id
WHERE d.document_key LIKE 'ssb:table:%' AND r.name = 'super_admin'
ORDER BY d.document_key;
\echo == SSB documents per role inside the transaction ==
SELECT r.name, count(DISTINCT d.id) AS ssb_docs
FROM roles r
LEFT JOIN document_roles dr ON dr.role_id = r.id
LEFT JOIN documents d ON d.id = dr.document_id
    AND d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL
GROUP BY r.name
ORDER BY r.name;
ROLLBACK;
\echo == rolled back ==
