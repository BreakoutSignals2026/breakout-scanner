"""Run on PythonAnywhere with existing GitHub token in environment."""
import os
import json
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def main():
    token=os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not token: raise SystemExit("Missing GITHUB_TOKEN or GH_TOKEN")
    url="https://api.github.com/repos/BreakoutSignals2026/breakout-scanner/actions/workflows/443212024/dispatches"
    data=json.dumps({"ref":"experiment/overnight-prediction","inputs":{"mode":"check"}}).encode()
    req=Request(url,data=data,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","Content-Type":"application/json","X-GitHub-Api-Version":"2022-11-28"})
    try:
        with urlopen(req,timeout=20) as response:
            print("Dispatch accepted:",response.status)
    except HTTPError as exc:
        raise SystemExit("Dispatch rejected: HTTP "+str(exc.code)) from None

if __name__=="__main__": main()
