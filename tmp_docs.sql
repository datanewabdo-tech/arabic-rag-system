\pset pager off
\echo == airtravel chunk 1 (full) ==
select c.text from chunks c join document_versions dv on dv.id = c.version_id
where dv.file_name = 'airtravel.csv' order by c.ordinal limit 1;
\echo == airtravel chunk flags ==
select c.ordinal, c.kind, c.is_table, c.sheet, c.page, c.token_count from chunks c
join document_versions dv on dv.id = c.version_id
where dv.file_name = 'airtravel.csv' order by c.ordinal limit 3;
\echo == xlsx chunk sample ==
select c.ordinal, c.kind, c.is_table, c.sheet, length(c.text), left(replace(c.text, chr(10), ' | '), 300)
from chunks c join document_versions dv on dv.id = c.version_id
where dv.file_name = 'file_example_XLSX_1000.xlsx' order by c.ordinal limit 5;
\echo == table registry ==
select table_name from information_schema.tables where table_schema = 'public' and table_name like '%table%';
