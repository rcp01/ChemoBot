#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Findet Redirect-Zirkellinks in Kategorie:Chemie
inklusive aller Unterkategorien.

Gesucht wird:

    Seite A enthält Link auf Seite B
    Seite B ist Redirect auf Seite A

Features:
- rekursive Unterkategorien
- bereits besuchte Seiten ignorieren
- nur Artikelnamespace
- schnelle direkte MediaWiki-API
- Batch-Redirect-Auflösung
- Sofortausgabe gefundener Zirkellinks
- Fortschrittsanzeige jede Minute
"""

import requests
import pywikibot
import threading
import time
from collections import deque

API_URL = "https://de.wikipedia.org/w/api.php"
ROOT_CATEGORY = "Chemie"

session = requests.Session()

session.headers.update({
    "User-Agent": (
        "ChemoBot/1.0 "
        "(https://de.wikipedia.org/wiki/Benutzer:ChemoBot; "
        "mail@example.com) "
        "Python requests"
    )
})

# ------------------------------------------------------------
# GLOBALE STATUSWERTE
# ------------------------------------------------------------

processed_pages = 0
total_pages = 0
start_time = time.time()

status_lock = threading.Lock()


# ------------------------------------------------------------
# API HELFER
# ------------------------------------------------------------

def api(params):

    params["format"] = "json"

    while True:

        try:

            r = session.get(
                API_URL,
                params=params,
                timeout=60
            )

            # Rate limit
            if r.status_code == 429:

                retry_after = r.headers.get("Retry-After")

                if retry_after:
                    wait_time = int(retry_after)
                else:
                    wait_time = 30

                print(
                    f"\n[RATE LIMIT] "
                    f"Warte {wait_time} Sekunden ...\n",
                    flush=True
                )

                time.sleep(wait_time)

                continue

            r.raise_for_status()

            # Kleine Pause zwischen Requests
            time.sleep(0.1)

            return r.json()

        except requests.RequestException as e:

            print(f"\n[REQUEST ERROR] {e}\n", flush=True)

            time.sleep(10)


# ------------------------------------------------------------
# STATUS THREAD
# ------------------------------------------------------------

def status_worker():

    while True:

        time.sleep(60)

        with status_lock:

            processed = processed_pages
            total = total_pages

        elapsed = int(time.time() - start_time)

        if total > 0:
            percent = (processed / total) * 100
        else:
            percent = 0

        print(
            f"\n[STATUS] "
            f"{processed}/{total} Seiten "
            f"({percent:.2f}%) durchsucht | "
            f"Laufzeit: {elapsed}s\n",
            flush=True
        )


# ------------------------------------------------------------
# KATEGORIEN REKURSIV DURCHLAUFEN
# ------------------------------------------------------------

def get_all_pages_recursive(root_category):

    visited_categories = set()
    visited_pages = set()

    queue = deque([root_category])

    while queue:

        cat = queue.popleft()

        if cat in visited_categories:
            continue

        visited_categories.add(cat)

        print(f"Kategorie: {cat}")

        cmcontinue = None

        while True:

            params = {
                "action": "query",
                "list": "categorymembers",
                "cmtitle": f"Kategorie:{cat}",
                "cmlimit": "200",
                "pllimit": "200"
            }

            if cmcontinue:
                params["cmcontinue"] = cmcontinue

            data = api(params)

            members = data["query"]["categorymembers"]

            for member in members:

                ns = member["ns"]
                title = member["title"]

                # Artikelnamespace
                if ns == 0:

                    if title not in visited_pages:
                        visited_pages.add(title)

                # Unterkategorie
                elif ns == 14:

                    subcat = title.replace("Kategorie:", "", 1)

                    if subcat not in visited_categories:
                        queue.append(subcat)

            if "continue" not in data:
                break

            cmcontinue = data["continue"]["cmcontinue"]

    return visited_pages


# ------------------------------------------------------------
# LINKS EINER SEITE HOLEN
# ------------------------------------------------------------

def get_links(title):

    links = []

    plcontinue = None

    while True:

        params = {
            "action": "query",
            "titles": title,
            "prop": "links",
            "plnamespace": "0",
            "pllimit": "max",
        }

        if plcontinue:
            params["plcontinue"] = plcontinue

        data = api(params)

        pages = data["query"]["pages"]

        for page in pages.values():

            if "links" in page:

                links.extend(
                    link["title"]
                    for link in page["links"]
                )

        if "continue" not in data:
            break

        plcontinue = data["continue"]["plcontinue"]

    return links


# ------------------------------------------------------------
# REDIRECTS IN BATCH AUFLÖSEN
# ------------------------------------------------------------

def resolve_redirects_batch(titles):

    redirects = {}

    BATCH_SIZE = 50

    titles = list(titles)

    for i in range(0, len(titles), BATCH_SIZE):

        batch = titles[i:i + BATCH_SIZE]

        params = {
            "action": "query",
            "titles": "|".join(batch),
            "redirects": 1,
        }

        data = api(params)

        if "redirects" in data["query"]:

            for r in data["query"]["redirects"]:

                redirects[r["from"]] = r["to"]

    return redirects


# ------------------------------------------------------------
# ZIRKELLINKS FINDEN
# ------------------------------------------------------------

def find_cycles(pages):

    global processed_pages

    cycles = []
    pages = sorted(pages)

    for page_title in pages:

        try:

            links = get_links(page_title)

            if links:

                redirects = resolve_redirects_batch(links)

                for link_title, redirect_target in redirects.items():

                    # Redirect zeigt zurück auf Ursprungsseite
                    if redirect_target == page_title:

                        cycle = (
                            page_title,
                            link_title,
                            redirect_target,
                        )
                        cycles.append(cycle)

                        print(
                            f"ZIRKELLINK: {page_title} -> "
                            f"{link_title} -> {redirect_target}",
                            flush=True
                        )

        except Exception as e:

            print(
                f"Fehler bei {page_title}: {e}",
                flush=True
            )

        finally:

            with status_lock:
                processed_pages += 1

    return cycles


# ------------------------------------------------------------
# ERGEBNISSE AUF WIKIPEDIA AUSGEBEN
# ------------------------------------------------------------

def write_cycles_to_wikipedia(
    cycles,
    page_title="Wikipedia:Redaktion Chemie/Arbeitslisten/Zirkellinks",
    summary="ChemoBot: Liste der Redirect-Zirkellinks",
):

    site = pywikibot.Site("de", "wikipedia")
    page = pywikibot.Page(site, page_title)

    lines = [
        "<!-- Erstellt von ChemoBot -->",
        "Diese Seite listet Redirect-Zirkellinks in Artikeln der Kategorie Chemie und wird von ChemoBot gepflegt.",
        "== Redirect-Zirkellinks ==",
        "",
    ]

    if cycles:
        lines.extend(
            f"* [[{page_title_a}]] -> [[{redirect_title}]] -> "
            f"[[{target_title}]]"
            for page_title_a, redirect_title, target_title in cycles
        )
    else:
        lines.append("Keine Zirkellinks gefunden.")

    page.text = "\n".join(lines) + "\n"
    page.save(
        summary=f"{summary} (Anzahl: {len(cycles)})",
        minor=False,
    )


# ------------------------------------------------------------
# MAIN
# ------------------------------------------------------------

def main():

    global total_pages

    print("Lade Kategorien und Seiten ...")

    pages = get_all_pages_recursive(ROOT_CATEGORY)

    total_pages = len(pages)

    print(f"\nGefundene Artikelseiten: {total_pages}\n")

    # Status-Thread starten
    t = threading.Thread(
        target=status_worker,
        daemon=True
    )

    t.start()

    print("Suche Zirkellinks ...\n")

    cycles = find_cycles(pages)

    write_cycles_to_wikipedia(cycles)

    elapsed = int(time.time() - start_time)

    print("\nFERTIG")
    print(f"Laufzeit: {elapsed}s")


if __name__ == "__main__":
    main()