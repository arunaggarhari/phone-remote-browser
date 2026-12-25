# Security

This tool gives full control of a phone and a computer to anyone who
has the private link. That is the feature, and it is also the risk.

- Only run it for devices you own.
- Never share your link or token, and never commit `.env` or the token
  file to a repository.
- Keep the server on `127.0.0.1` and expose it through Tailscale Serve,
  Tailscale Funnel, or Cloudflare Tunnel. Do not port-forward it raw.
- If a link leaks, delete the token file and restart the server. The old
  link stops working at once.
- Prefer Tailscale Serve (private to your account) over Funnel (public
  link) whenever you can.

Found a security problem in the code itself? Please open an issue
describing it without including any real token, IP address, or link.
