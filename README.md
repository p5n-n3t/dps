# DPS

A read-only, dependency-free Python 3 Docker inventory for mobile SSH and desktop terminals.

## Install
```sh
git clone https://github.com/p5n-n3t/dps.git ~/dps
cd ~/dps
./install.sh
```
Requires Python 3 and Docker access. Reopen your shell or source its aliases. Run `dps --sudo-proxy` to read root-only aaPanel/nginx configuration via noninteractive sudo. No permissions are changed. On terminals supporting OSC 8, public routes are clickable; otherwise they remain text.

## Usage
- `dps`: auto responsive grouped inventory
- `dps -a`: include stopped containers
- `dps --width 42`: simulate a narrow terminal
- `dps --layout compact`: vertical table
- `dps --layout table`: horizontal table where width permits
- `dps --filter ollama`: match group, name or state
- `dps --json`: structured output
- `dps --full-names`: retain Docker names
- `dps --no-color --no-links`: plain output
- `dps --no-proxy`: skip proxy discovery
- `dps --sudo-proxy`: inspect active nginx configuration using existing sudo access
- `dps --config /path/config.json`: custom mappings

Host>container ports omit duplicated IPv4/IPv6 bindings; non-TCP protocol is shown. Internal-only ports use "int". Names use Compose service/project labels. Uptime is time since the latest start, not creation. Running without healthcheck means running, not necessarily healthy.

## Routing
DPS correlates published host ports, container IPs and network aliases with active nginx proxy_pass directives and local Cloudflare tunnel YAML. Single-target nginx upstreams are supported. It does not infer routes from DNS alone, and remotely managed Cloudflare tunnel ingress must be supplied via a local config (never put credentials in this file). Dynamic nginx variables, multi-target upstreams, and indirect proxy hops are not resolved automatically. A configured URL is not a guarantee of external reachability.

Example ~/.config/dps/config.json:
```json
{
  "groups": {"some_compose_project": "My App"},
  "names": {"some_compose_project-web-1": "web"},
  "routes": [{"url": "https://gateway.example.com", "origin": "http://127.0.0.1:4000"}],
  "urls": {"my-container": ["https://app.example.com"]}
}
```

No runtime inventory, local configs or credentials are committed to this repository.

## Remotely managed Cloudflare tunnels

For automatic API discovery, set a Cloudflare API token scoped to Cloudflare Tunnel:Read in the environment variable DPS_CLOUDFLARE_TOKEN, then add a cloudflare object to your private config with account_id and tunnel_ids (array of IDs). Run dps --cloudflare to refresh those routes. No token is stored or displayed. Path-based tunnel rules can be supplied as explicit URLs. Without a token, a private local route mapping can be provided in the config. The default command remains offline apart from Docker and local configuration reads.
