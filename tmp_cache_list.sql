select key, prompt_name, prompt_version, completion_tokens, length(output) as len, created_at
from llm_cache
where prompt_name like 'answer\_%'
order by created_at desc
limit 25;
