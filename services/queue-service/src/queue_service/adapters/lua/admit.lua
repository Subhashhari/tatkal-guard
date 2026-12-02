-- Atomically admit the first N users (plan §5.3).
-- KEYS[1] = q:{train_id}, KEYS[2] = adm_total:{train_id}
-- ARGV[1] = n, ARGV[2] = ttl_s, ARGV[3] = issued_ms, ARGV[4] = train_id, ARGV[5] = jti prefix
-- Writes adm:{train_id}:{user_id} = "<jti>|<issued_ms>" with TTL; returns {user, jti, ...}.
local n = tonumber(ARGV[1])
if n <= 0 then return {} end
local popped = redis.call('ZPOPMIN', KEYS[1], n)
local out = {}
for i = 1, #popped, 2 do
  local user = popped[i]
  local jti = ARGV[5] .. '-' .. tostring((i + 1) / 2)
  redis.call('SET', 'adm:' .. ARGV[4] .. ':' .. user, jti .. '|' .. ARGV[3], 'EX', tonumber(ARGV[2]))
  out[#out + 1] = user
  out[#out + 1] = jti
end
if #out > 0 then redis.call('INCRBY', KEYS[2], #out / 2) end
return out
