"""Optional, read-only episode inventory and explicit library refresh."""
import hashlib
import json
import re
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def configuration(q):
    url = q["url"].strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or "\\" in url
            or any(c.isspace() for c in url) or parts.scheme != "https"):
        raise ValueError("Use an HTTPS server URL without credentials or query parameters.")
    kind = q["kind"]
    section = q.get("section","").strip()
    if kind not in ("Plex","Jellyfin") or (kind == "Plex" and not re.fullmatch("[0-9]+",section)):
        raise ValueError("Enter the Plex TV library number.")
    return kind, url, section


def fetch(kind, url, section, token, refresh=False):
    plex = kind == "Plex"
    headers = {"Accept":"application/json", "X-Plex-Token" if plex else "X-Emby-Token":token}
    if plex:
        headers["X-Plex-Client-Identifier"]="local.episodematcher.gui"
        headers["X-Plex-Product"]="Episode Matcher"
    base = f"/library/sections/{section}" if plex else "/Library"
    def request(path, method="GET"):
        req = urllib.request.Request(url+path, headers=headers, method=method)
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as response:
            if refresh:
                return {}
            data = response.read(16_000_001)
            if len(data)>16_000_000:
                raise ValueError("Oversized library page")
            return json.loads(data)
    if refresh:
        request(base+("/refresh" if plex else "/Refresh"), "GET" if plex else "POST")
        return
    for start in range(0,100000,200):
        if plex:
            page=request(base+f"/all?type=4&X-Plex-Container-Start={start}&X-Plex-Container-Size=200")["MediaContainer"]
            items=page.get("Metadata",[])
            for e in items:
                yield e.get("grandparentTitle"),e.get("parentIndex"),e.get("index")
            total=page.get("totalSize")
        else:
            params=dict(Recursive="true",IncludeItemTypes="Episode",StartIndex=start,Limit=200)
            if section:
                params["ParentId"]=section
            page=request("/Items?"+urllib.parse.urlencode(params))
            items=page["Items"]
            for e in items:
                yield e.get("SeriesName"),e.get("ParentIndexNumber"),e.get("IndexNumber")
            total=page.get("TotalRecordCount")
        if total is not None and start+len(items)>=total or total is None and len(items)<200:
            return
        if len(items)!=200:
            break
    raise ValueError("Incomplete inventory")


def command(q, backend):
    kind,url,section=configuration(q)
    key=hashlib.sha256((kind+"|"+url+"|"+section).encode()).hexdigest()
    service="EpisodeMatcher.MediaServer"
    supplied=q.get("token","").strip()
    token=supplied or backend.get_password(service,key)
    if not token:
        raise ValueError("Save a server token in Settings before connecting.")
    try:
        if q["op"]=="refreshServer":
            list(fetch(kind,url,section,token,True))
            return {}
        title=q.get("title","").casefold().strip()
        matches={n for name,season,n in fetch(kind,url,section,token)
                 if name and name.casefold().strip()==title and season==q.get("season") and type(n) is int}
    except Exception:
        raise ValueError("Library request failed. Check the server address, certificate, library and access token.") from None
    if supplied:
        backend.set_password(service,key,supplied)
    return {"episodes":sorted(matches)}
