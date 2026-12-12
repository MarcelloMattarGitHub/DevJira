"""Cliente mínimo da API REST do Jira Cloud."""
from collections import defaultdict
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor

import requests

PAGE_SIZE = 100


class JiraError(Exception):
    pass


class JiraClient:
    def __init__(self, url: str, email: str, token: str):
        url = url.strip().rstrip("/")
        if not url.startswith("http"):
            url = "https://" + url
        self.base = url
        self.session = requests.Session()
        self.session.auth = (email.strip(), token.strip())
        self.session.headers["Accept"] = "application/json"

    def _get(self, path: str, **params):
        try:
            r = self.session.get(f"{self.base}/rest/api/3{path}", params=params, timeout=30)
        except requests.RequestException as e:
            raise JiraError(f"Falha de conexão: {e}") from e
        if r.status_code == 401:
            raise JiraError("Credenciais inválidas (verifique e-mail e API token).")
        if r.status_code == 403:
            raise JiraError("Sem permissão para listar usuários.")
        if not r.ok:
            raise JiraError(f"Jira respondeu {r.status_code}: {r.text[:200]}")
        return r.json()

    def get_users(self, only_active: bool = True) -> list[dict]:
        """Todas as pessoas (contas Atlassian) do site, ordenadas por nome."""
        self._get("/myself")  # valida as credenciais (sem isso o Jira responde como anônimo)
        users, start = [], 0
        while True:
            page = self._get("/users/search", startAt=start, maxResults=PAGE_SIZE)
            if not page:
                break
            users.extend(page)
            start += len(page)
        users = [
            u for u in users
            if u.get("accountType") == "atlassian" and (u.get("active") or not only_active)
        ]
        return sorted(users, key=lambda u: (u.get("displayName") or "").lower())

    def _search_issues(self, jql: str, fields: str, limit: int | None = None) -> list[dict]:
        issues, token = [], None
        while True:
            params = {"jql": jql, "fields": fields, "maxResults": min(limit or 100, 100)}
            if token:
                params["nextPageToken"] = token
            page = self._get("/search/jql", **params)
            issues.extend(page.get("issues", []))
            token = page.get("nextPageToken")
            if limit or page.get("isLast", True) or not token:
                return issues

    def get_active_projects(self, days: int = 60) -> list[dict]:
        """Projetos com ao menos um card aberto e algum worklog nos últimos `days` dias."""
        desde = (date.today() - timedelta(days=days)).isoformat()
        issues = self._search_issues(f'worklogDate >= "{desde}"', "project")
        com_horas = {i["fields"]["project"]["key"] for i in issues}

        def tem_aberto(key: str) -> bool:
            return bool(self._search_issues(
                f'project = "{key}" AND statusCategory != Done', "project", limit=1))

        with ThreadPoolExecutor(max_workers=6) as pool:
            abertos = dict(zip(com_horas, pool.map(tem_aberto, com_horas)))
        return [p for p in self.get_projects() if abertos.get(p["key"])]

    def get_project_resources(self, key: str, days: int = 60) -> list[dict]:
        """Pessoas do projeto: horas lançadas nos últimos `days` dias e cards abertos atribuídos.

        Retorna [{name, seconds, open}], ordenada por horas e depois por cards abertos.
        """
        desde = (date.today() - timedelta(days=days)).isoformat()
        pessoas: dict[str, dict] = {}

        def pessoa(account_id: str, nome: str) -> dict:
            return pessoas.setdefault(account_id or nome, {"name": nome, "seconds": 0, "open": 0})

        for i in self._search_issues(f'project = "{key}" AND statusCategory != Done', "assignee"):
            a = i["fields"].get("assignee")
            if a:
                pessoa(a.get("accountId"), a.get("displayName", "?"))["open"] += 1

        com_horas = [i["key"] for i in self._search_issues(
            f'project = "{key}" AND worklogDate >= "{desde}"', "summary")]

        def worklogs(issue_key: str) -> list[tuple]:
            out, offset = [], 0
            while True:
                wl = self._get(f"/issue/{issue_key}/worklog", startAt=offset, maxResults=1000)
                for w in wl.get("worklogs", []):
                    if w["started"][:10] >= desde:
                        au = w.get("author", {})
                        out.append((au.get("accountId"), au.get("displayName", "?"),
                                    w.get("timeSpentSeconds", 0)))
                offset += len(wl.get("worklogs", []))
                if not wl.get("worklogs") or offset >= wl.get("total", 0):
                    return out

        with ThreadPoolExecutor(max_workers=6) as pool:
            for parte in pool.map(worklogs, com_horas):
                for account_id, nome, seg in parte:
                    pessoa(account_id, nome)["seconds"] += seg
        return sorted(pessoas.values(), key=lambda r: (-r["seconds"], -r["open"], r["name"].lower()))

    def get_hours_report(self, start: str, end: str) -> list[dict]:
        """Horas de todas as pessoas em [start, end): uma busca de issues e uma leitura de
        worklogs por issue (em paralelo), agrupadas por autor.

        Retorna [{account_id, name, seconds, days, issues}], ordenada por horas.
        """
        keys = [i["key"] for i in self._search_issues(
            f'worklogDate >= "{start}" AND worklogDate < "{end}"', "summary")]

        def worklogs(key: str) -> list[tuple]:
            out, offset = [], 0
            while True:
                wl = self._get(f"/issue/{key}/worklog", startAt=offset, maxResults=1000)
                for w in wl.get("worklogs", []):
                    if start <= w["started"][:10] < end:
                        au = w.get("author", {})
                        out.append((au.get("accountId") or au.get("displayName", "?"),
                                    au.get("displayName", "?"), key,
                                    w["started"][:10], w.get("timeSpentSeconds", 0)))
                offset += len(wl.get("worklogs", []))
                if not wl.get("worklogs") or offset >= wl.get("total", 0):
                    return out

        pessoas: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            for parte in pool.map(worklogs, keys):
                for account_id, nome, key, dia, seg in parte:
                    p = pessoas.setdefault(account_id, {"account_id": account_id, "name": nome,
                                                        "seconds": 0, "days": set(), "issues": set()})
                    p["seconds"] += seg
                    p["days"].add(dia)
                    p["issues"].add(key)
        return sorted(({**p, "days": len(p["days"]), "issues": len(p["issues"])}
                       for p in pessoas.values()), key=lambda r: -r["seconds"])

    def get_projects(self) -> list[dict]:
        """Projetos não arquivados nem na lixeira (status 'live'), ordenados por nome."""
        projects, start = [], 0
        while True:
            page = self._get("/project/search", startAt=start, maxResults=PAGE_SIZE,
                             status="live", expand="lead")
            values = page.get("values", [])
            projects.extend(values)
            start += len(values)
            if page.get("isLast", True) or not values:
                break
        return sorted(projects, key=lambda p: (p.get("name") or "").lower())

    def get_worked_hours(self, account_id: str, start: str, end: str) -> list[dict]:
        """Horas lançadas (worklogs) da pessoa em [start, end) — datas 'YYYY-MM-DD'.

        Retorna uma lista de {key, summary, seconds, dates}, uma por issue, ordenada por horas.
        """
        jql = (f'worklogAuthor = "{account_id}" AND worklogDate >= "{start}" '
               f'AND worklogDate < "{end}"')
        issues, token = [], None
        while True:
            params = {"jql": jql, "fields": "summary", "maxResults": 100}
            if token:
                params["nextPageToken"] = token
            page = self._get("/search/jql", **params)
            issues.extend(page.get("issues", []))
            token = page.get("nextPageToken")
            if page.get("isLast", True) or not token:
                break

        result = []
        for issue in issues:
            seconds, offset, dates = 0, 0, set()
            while True:
                wl = self._get(f"/issue/{issue['key']}/worklog", startAt=offset, maxResults=1000)
                for w in wl.get("worklogs", []):
                    # 'started' vem como 2026-10-04T10:00:00.000-0300; a data é o que importa
                    if (w.get("author", {}).get("accountId") == account_id
                            and start <= w["started"][:10] < end):
                        seconds += w.get("timeSpentSeconds", 0)
                        dates.add(w["started"][:10])
                offset += len(wl.get("worklogs", []))
                if not wl.get("worklogs") or offset >= wl.get("total", 0):
                    break
            if seconds:
                result.append({"key": issue["key"],
                               "summary": issue["fields"].get("summary", ""),
                               "seconds": seconds, "dates": sorted(dates)})
        return sorted(result, key=lambda r: -r["seconds"])

    def get_monthly_hours(self, account_id: str, start: str, end: str) -> dict[str, int]:
        """Segundos lançados pela pessoa por mês em [start, end): {'YYYY-MM': segundos}.

        Uma única busca de issues e uma leitura de worklogs por issue, em paralelo,
        em vez de repetir a consulta para cada mês.
        """
        jql = (f'worklogAuthor = "{account_id}" AND worklogDate >= "{start}" '
               f'AND worklogDate < "{end}"')
        keys, token = [], None
        while True:
            params = {"jql": jql, "fields": "summary", "maxResults": 100}
            if token:
                params["nextPageToken"] = token
            page = self._get("/search/jql", **params)
            keys.extend(i["key"] for i in page.get("issues", []))
            token = page.get("nextPageToken")
            if page.get("isLast", True) or not token:
                break

        def worklogs(key: str) -> dict[str, int]:
            out, offset = defaultdict(int), 0
            while True:
                wl = self._get(f"/issue/{key}/worklog", startAt=offset, maxResults=1000)
                for w in wl.get("worklogs", []):
                    if (w.get("author", {}).get("accountId") == account_id
                            and start <= w["started"][:10] < end):
                        out[w["started"][:7]] += w.get("timeSpentSeconds", 0)
                offset += len(wl.get("worklogs", []))
                if not wl.get("worklogs") or offset >= wl.get("total", 0):
                    return out

        total = defaultdict(int)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for part in pool.map(worklogs, keys):
                for month, sec in part.items():
                    total[month] += sec
        return dict(total)
