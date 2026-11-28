"""SQLite cache for every external call.

Key = tool name + sorted args. TTL: SAM 24h, USAspending 7 days.
With OFFLINE=1, only recorded fixtures from fixtures/ are served.

Not implemented yet.
"""
