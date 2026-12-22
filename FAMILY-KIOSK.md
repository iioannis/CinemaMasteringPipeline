# Family poster display

The following optional Caddy fragment belongs inside a trusted, LAN-only site on the cinema PC. Use the same port that Studio uses. Only the family page, its filtered list and the two approved asset types are proxied. The playlist with local paths stays private.

```caddyfile
@familyDisplay {
    method GET
    path_regexp familyDisplay ^/family/(list|[a-f0-9-]{36}/(poster|trailer))?$
}
handle @familyDisplay {
    reverse_proxy 127.0.0.1:8766 {
        header_up Host 127.0.0.1:8766
        header_up -Origin
    }
}
```

Use a dedicated site without a general file server or directory listing. Point the tablet at /family/ with the trailing slash. Keep the existing adult poster page out of the child kiosk. Validate the rules against your Caddy configuration before reloading. Studio must be running. Test with one allowed poster and one blocked poster, then revoke access and check the display again. The local preview sequencer should reload http://127.0.0.1:8766/family/trailers.m3u at the start of each family show and skip previews if unavailable. Avoid falling back to an unfiltered trailer folder.
