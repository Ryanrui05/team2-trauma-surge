# Claude Desktop + MCP on macOS (as set up for the demo)

The server is `app/mcp_server.py`. It signs in as the read-only service user `TRAUMA_APP` with a key pair and offers five tools: `list_tables`, `describe_table`, `run_query` (read-only, max 500 rows), `surge_at`, `reconciliation`.

1. Install it outside `~/Documents`, so Claude Desktop can start it without macOS file-permission prompts:

   ```bash
   mkdir -p ~/.trauma-mcp/app
   cp app/mcp_server.py app/sf.py app/sqlguard.py ~/.trauma-mcp/app/
   python3 -m venv ~/.trauma-mcp/venv
   ~/.trauma-mcp/venv/bin/pip install "mcp>=1.2" "snowflake-connector-python>=3.12" "cryptography>=42" "pandas>=2.0"
   ```

2. Keep the private key from `app/make_keypair.py` at `~/.snowflake/trauma/rsa_key.p8` (permissions 600; never commit it).

3. Claude Desktop → Settings → Developer → Edit Config, and add under `mcpServers`:

   ```json
   "trauma-surge": {
     "command": "/Users/<you>/.trauma-mcp/venv/bin/python",
     "args": ["/Users/<you>/.trauma-mcp/app/mcp_server.py"],
     "env": {
       "SF_ACCOUNT": "<account-identifier>",
       "SF_USER": "TRAUMA_APP",
       "SF_PRIVATE_KEY_PATH": "/Users/<you>/.snowflake/trauma/rsa_key.p8"
     }
   }
   ```

4. Quit Claude Desktop fully and reopen it; **trauma-surge** appears under the connectors icon.

Tested over stdio: all 5 tools load; `surge_at("Sat", 23)` returns South Shore, Greater Grand Crossing and Englewood as the top areas and 55th St as the slowest corridor; `run_query("DROP TABLE …")` is refused.
