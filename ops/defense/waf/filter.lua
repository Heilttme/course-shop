local cjson = require "cjson"
local resty_lock = require "resty.lock"
local method = ngx.req.get_method()
local path = ngx.var.uri
local function reject(status, reason, message)
    ngx.var.decision = reason
    ngx.status = status
    ngx.header["Content-Type"] = "application/json; charset=utf-8"
    ngx.header["Cache-Control"] = "no-store"
    ngx.say(cjson.encode({detail = message}))
    return ngx.exit(status)
end

if path == "/shop/api/admin" or path:sub(1, 16) == "/shop/api/admin/" then
    if ngx.var.admin_allowed ~= "1" then
        return reject(403, "ip_acl", "Этот IP-адрес не допущен к администрированию")
    end
end

if method ~= "GET" and method ~= "HEAD" and method ~= "POST"
        and method ~= "PUT" and method ~= "DELETE" then
    return reject(405, "method", "Метод запроса запрещён")
end

if method == "POST" or method == "PUT" then
    local content_type = ngx.var.content_type or ""
    local media_type = (content_type:match("^([^;]+)") or ""):match("^%s*(.-)%s*$")
    if media_type:lower() ~= "application/json" then
        return reject(415, "media_type", "Ожидается Content-Type: application/json")
    end
end

local windows = ngx.shared.request_windows
local ip = ngx.var.remote_addr
local lock = resty_lock:new("window_locks", {timeout = 0.05, exptime = 1})
if not lock or not lock:lock(ip) then
    return reject(503, "rate_storage", "Сервис временно недоступен")
end
local now = ngx.now()
local previous = windows:get(ip)
local current = {}
if previous then
    for _, timestamp in ipairs(cjson.decode(previous)) do
        if timestamp > now - 60 then
            current[#current + 1] = timestamp
        end
    end
end
if #current >= 10 then
    lock:unlock()
    ngx.header["Retry-After"] = math.max(1, math.ceil(current[1] + 60 - now))
    return reject(429, "rate_limit", "Не более 10 запросов в минуту с одного IP")
end
current[#current + 1] = now
local stored = windows:safe_set(ip, cjson.encode(current), 60)
lock:unlock()
if not stored then
    return reject(503, "rate_storage", "Сервис временно недоступен")
end
