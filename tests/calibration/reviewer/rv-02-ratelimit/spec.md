# Per-key rate limiting for the public API

R1: Each API key may make at most 600 requests per minute.
R2: The limit is enforced per key across all API servers.
R3: A request over the limit gets HTTP 429 with a Retry-After header in seconds.
R4: Counts are kept in the existing Redis cluster.
R5: Keys on the enterprise plan get 6,000 requests per minute.
R6: Requests over the limit are not counted toward the limit.
R7: Limits apply from the release date to every key.
