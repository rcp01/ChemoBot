import html
import time

import mwparserfromhell
import pywikibot
import requests


CL_INVENTORY_TEMPLATE = "CL Inventory"
CHEMICAL_INFOBOX_TEMPLATE = "Infobox Chemikalie"
ECHA_TEMPLATE = "ECHA CHEM Selbsteinstufung"
ECHA_BASE_URL = "https://chem.echa.europa.eu"


def normalize_template_name(name):
    name = name.strip_code() if hasattr(name, "strip_code") else str(name)
    name = name.strip().replace("_", " ")
    if ":" in name:
        name = name.split(":", 1)[1]
    return " ".join(name.split()).casefold()


def find_templates(wikicode, template_name):
    expected_name = normalize_template_name(template_name)
    return [
        template
        for template in wikicode.filter_templates(recursive=True)
        if normalize_template_name(template.name) == expected_name
    ]


def get_parameter(template, parameter_name):
    expected_name = parameter_name.casefold()
    for parameter in template.params:
        if parameter.name.strip_code().strip().casefold() == expected_name:
            return html.unescape(parameter.value.strip_code()).strip()
    return ""


def normalize_name(name):
    name = html.unescape(name).replace("\xa0", " ")
    return " ".join(name.split())


def get_echa_data(session, echa_id):
    safe_id = requests.utils.quote(echa_id, safe=".")
    headers = {"User-Agent": "ChemoBot/1.0 (Wikipedia chemistry maintenance)"}

    try:
        substance_response = session.get(
            f"{ECHA_BASE_URL}/api-substance/v1/substance/{safe_id}",
            headers=headers,
            timeout=20,
        )
        substance_response.raise_for_status()
        substance = substance_response.json()
        echa_name = substance.get("rmlName", "").strip()
        if not echa_name:
            return None, "Keine Daten auf Zielseite"

        industry_response = session.get(
            f"{ECHA_BASE_URL}/api-cnl-inventory/industry/{safe_id}/classifications",
            headers=headers,
            timeout=20,
        )
        industry_response.raise_for_status()
        industry_data = industry_response.json()
        if not industry_data.get("items"):
            return echa_name, "Keine Daten auf Zielseite"

        return echa_name, ""
    except (requests.RequestException, ValueError, AttributeError) as error:
        return None, f"ECHA-Abfrage fehlgeschlagen: {error}"


def replace_template(template, echa_id):
    template.name = ECHA_TEMPLATE
    parameters = list(template.params)
    id_parameter = next(
        (
            parameter
            for parameter in parameters
            if parameter.name.strip_code().strip().casefold() == "id"
        ),
        None,
    )
    if id_parameter:
        id_parameter.value = echa_id
    else:
        template.add("ID", echa_id, before="Name")

    for parameter in parameters:
        if parameter.name.strip_code().strip().casefold() == "harmonisiert":
            template.remove(parameter.name)


def log_result(title, status, echa_id="", reason=""):
    details = f" (ECHA-ID: {echa_id})" if echa_id else ""
    if reason:
        details += f" - {reason}"
    print(f"{status}: {title}{details}", flush=True)


def process_page(page, session, echa_cache):
    original_text = page.text
    wikicode = mwparserfromhell.parse(original_text)
    infoboxes = find_templates(wikicode, CHEMICAL_INFOBOX_TEMPLATE)
    cl_templates = find_templates(wikicode, CL_INVENTORY_TEMPLATE)

    if not infoboxes:
        log_result(page.title(), "Übersprungen", reason="Artikel hat keine IB Chem")
        return False

    echa_id = get_parameter(infoboxes[0], "ECHA-ID")
    if not echa_id:
        log_result(page.title(), "Übersprungen", reason="Infobox Chemie hat keine ECHA-ID")
        return False

    replacements = []
    for cl_template in cl_templates:
        old_name = get_parameter(cl_template, "Name")
        if echa_id not in echa_cache:
            echa_cache[echa_id] = get_echa_data(session, echa_id)
        echa_name, error = echa_cache[echa_id]

        if error:
            log_result(page.title(), "Übersprungen", echa_id, error)
            continue
        if normalize_name(old_name) != normalize_name(echa_name):
            log_result(page.title(), "Übersprungen", echa_id, "Name abweichend")
            continue

        replace_template(cl_template, echa_id)
        replacements.append(echa_id)

    updated_text = str(wikicode)
    if updated_text == original_text:
        return False

    page.text = updated_text
    page.save(
        summary="ChemoBot: CL Inventory durch ECHA CHEM Selbsteinstufung ersetzt",
        minor=False,
    )
    for replacement_id in replacements:
        log_result(page.title(), "Ersetzt", replacement_id)
    return True


def main():
    site = pywikibot.Site("de", "wikipedia")
    target_template = pywikibot.Page(site, f"Vorlage:{ECHA_TEMPLATE}")
    if not target_template.exists():
        raise RuntimeError(
            f"Die Zielvorlage {target_template.title()} existiert nicht; "
            "vor dem Lauf zuerst anlegen."
        )

    template_page = pywikibot.Page(site, f"Vorlage:{CL_INVENTORY_TEMPLATE}")
    session = requests.Session()
    echa_cache = {}
    pages_changed = 0
    articles_checked = 0
    start_time = time.time()

    for page_number, page in enumerate(template_page.embeddedin(), start=1):
        if page.namespace() != 0 or page.isRedirectPage():
            continue

        articles_checked += 1
        print(f"{articles_checked}. Artikel: {page.title()}")

        try:
            if process_page(page, session, echa_cache):
                pages_changed += 1
        except Exception as error:
            log_result(
                page.title(),
                "Fehler",
                reason=f"Seitenverarbeitung fehlgeschlagen: {error}",
            )

    print(
        f"Fertig: {pages_changed} Artikel geändert, "
        f"Laufzeit: {time.time() - start_time:.1f} Sekunden."
    )


if __name__ == "__main__":
    main()