"""python -m hjemmet"""

import uvicorn

uvicorn.run("hjemmet.api:app", host="0.0.0.0", port=8000, access_log=False, server_header=False)
