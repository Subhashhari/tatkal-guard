-- Join the waiting room idempotently (plan §5.3).
-- KEYS[1] = q:{train_id}             ZSET member=user_id score=Redis server time in microseconds
-- KEYS[2] = adm:{train_id}:{user_id} admission record (exists once admitted)
-- KEYS[3] = q_last:{train_id}        last score handed out (keeps scores strictly increasing)
-- ARGV[1] = user_id
-- The score comes from Redis TIME, made strictly increasing, so the order in which joins run
-- inside Redis IS the queue order and the returned position is final.
-- Returns {-1, length} if already admitted, else {0-based position, length}.
if redis.call('EXISTS', KEYS[2]) == 1 then
  return {-1, redis.call('ZCARD', KEYS[1])}
end
if redis.call('ZSCORE', KEYS[1], ARGV[1]) == false then
  local t = redis.call('TIME')
  local score = tonumber(t[1]) * 1000000 + tonumber(t[2])
  local last = tonumber(redis.call('GET', KEYS[3]) or '0')
  if score <= last then score = last + 1 end
  redis.call('SET', KEYS[3], string.format('%.0f', score), 'EX', 86400)
  redis.call('ZADD', KEYS[1], score, ARGV[1])
end
return {redis.call('ZRANK', KEYS[1], ARGV[1]), redis.call('ZCARD', KEYS[1])}
