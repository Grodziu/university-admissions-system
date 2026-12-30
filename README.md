# System Rekrutacji na Studia — Rekrutacja PK

> **Język / Language:** **Polski** · [English](README.en.md)

Kompletny system informatyczny do prowadzenia rekrutacji na studia (I stopnia, II stopnia oraz podyplomowe) wraz z modułem zakwaterowania w domach studenckich, publikacją niemutowalnych list rankingowych i asynchronicznym audytem zdarzeń.

## Jak działa system

System udostępnia dwa tryby wdrożenia na wspólnym rdzeniu domenowym:

1. **Wariant serwerowy (Docker Compose — zalecany do wdrożenia):**
   - `api-gateway` (WSGI) — jedyny publiczny punkt wejścia (routing, `X-Request-ID`, limitowanie ruchu HTTP `429`, `/gateway/health`, `/gateway/metrics`).
   - `admissions-core` (Django / DRF + PostgreSQL 17) — rdzeń transakcyjny, katalog 58 ofert, portal WWW, silnik reguł punktacji (`Decimal`), wyzwalacze integralności oraz producent zdarzeń Kafka po zatwierdzeniu transakcji (`transaction.on_commit`).
   - `web-client` — niezależny klient usługowy bez bezpośredniego dostępu do baz danych (komunikacja wyłącznie przez `api-gateway`).
   - `notification-audit` + `audit-db` (osobny PostgreSQL 17) — idempotentny konsument **Apache Kafka 3.9 (KRaft)** zapisujący zdarzenia i metryki opóźnień (`/events/metrics`) z obsługą kolejki błędów (`DLQ`).
2. **Wariant lokalny / LAN (Windows x64):**
   - Samodzielny serwer Django + PostgreSQL 17 uruchamiany z kodu źródłowego lub przenośnego pakietu `RekrutacjaPK.exe`.
   - **Gość, Kandydat i Komisja** korzystają z responsywnego portalu WWW w przeglądarce (HTML5 / HTMX / Alpine.js, bez Node.js, z lokalnymi zasobami statycznymi i mapami offline).
   - **Administrator** korzysta z aplikacji desktopowej **PySide6 (Qt)** na hoście lub zdalnie przez LAN/HTTPS (parowanie kodem połączenia).

### Główne funkcje

- **Kandydat:** rejestracja i TOTP (2FA) z jednorazowym kodem odzyskiwania, profil danych i wersjonowanych dokumentów (utrwalanych w migawce w chwili złożenia zgłoszenia), niezależne zgłoszenia na wiele kierunków, wniosek o akademik z geokodowaniem odległości, ślubowanie i podgląd legitymacji, powiadomienia oraz kontakt z komisją.
- **Komisja:** kolejka weryfikacji dokumentów i opłat (w tym operacje zbiorcze), ranking na żywo, atomowa publikacja list rankingowych i korekty wersji, eksport przyjętych do CSV, zbiorczy przydział akademików, obsługa pytań kandydatów.
- **Administrator:** konfiguracja edycji, tur, ofert i kont, tworzenie oraz odtwarzanie weryfikowanych kopii zapasowych (`pg_dump -Fc` + archiwum załączników z sumami SHA-256), sterowanie trybem sieciowym oraz dostęp do dziennika audytu.

---

## Wymagania i składniki zewnętrzne (poza repozytorium)

Repozytorium zawiera wyłącznie kod źródłowy, migracje, zasoby publiczne, manifesty Docker oraz dokumentację techniczną. Poniższe składniki nie są przechowywane w Git (`.gitignore`) i należy je zapewnić we własnym zakresie zależnie od wybranego trybu uruchomienia:

| Składnik | Kiedy wymagany | Skąd pobrać / jak przygotować |
| --- | --- | --- |
| **Docker Engine / Docker Desktop** (z Docker Compose v2) | Wariant serwerowy (Compose) | [docs.docker.com/get-docker](https://docs.docker.com/get-docker/) — obrazy bazowe (`python:3.13-slim`, `postgres:17-alpine`, `apache/kafka:3.9.0`) pobierają się automatycznie podczas `docker compose up --build`. |
| **Plik środowiskowy instancji** (`.env.tenant-<nazwa>`) | Wariant wieloinstancyjny (per uczelnia) | Generowany automatycznie z losowymi hasłami i kluczami przez `python tools/provision_tenant.py` lub ręcznie na podstawie szablonu [`.env.tenant.example`](.env.tenant.example). |
| **Python 3.13+ (x64)** i pakiety z `requirements.txt` | Uruchomienie lokalne ze źródeł / budowa pakietu | [python.org/downloads](https://www.python.org/downloads/) oraz `pip install -r requirements.txt` (lub `requirements-lock.txt` dla zamrożonych wersji). |
| **Binaria PostgreSQL 17.12 dla Windows x64** (`vendor/pgsql/`) | Uruchomienie lokalne ze źródeł na Windows oraz `build_portable.py` | Pobierz archiwum ZIP z [EnterpriseDB PostgreSQL Binaries](https://www.enterprisedb.com/download-postgresql-binaries) i wypakuj tak, aby w katalogu projektu istniały ścieżki `vendor/pgsql/bin/`, `vendor/pgsql/lib/` i `vendor/pgsql/share/`. |
| **Cloudflare Tunnel (`cloudflared.exe`)** | Opcjonalny publiczny adres HTTPS w trybie lokalnym | Pobierz z [github.com/cloudflare/cloudflared/releases](https://github.com/cloudflare/cloudflared/releases) i umieść w `vendor/cloudflared/cloudflared.exe` lub dodaj do systemowego `PATH`. |
| **Serwer SMTP** | Opcjonalna wysyłka powiadomień e-mail | Przekazywany wyłącznie zmiennymi środowiskowymi: `PK_SMTP_HOST`, `PK_SMTP_FROM`, opcjonalnie `PK_SMTP_PORT` (domyślnie `587`), `PK_SMTP_SECURITY` (`starttls` lub `ssl`), `PK_SMTP_USER`, `PK_SMTP_PASSWORD`. |

Katalogi robocze `.venv/`, `runtime/` (lokalna baza, załączniki i logi), `dist/`, `build/` oraz pliki `.env*` powstają lokalnie po uruchomieniu i pozostają poza kontrolą wersji.

---

## Pobranie i uruchomienie

### 1. Pobranie repozytorium

```bash
git clone https://github.com/Grodziu/university-admissions-system.git
cd university-admissions-system
```

### 2. Uruchomienie serwerowe przez Docker Compose (zalecane)

#### Pojedyncza instancja (szybki start lokalny / testowy)

```bash
docker compose up --build -d
docker compose ps
```

Po osiągnięciu statusu `healthy` dla wszystkich 7 usług aplikacja jest dostępna pod adresem:
- Portal i API przez bramę: `http://localhost:8080`
- Stan bramy: `http://localhost:8080/gateway/health`

> Przed uruchomieniem produkcyjnym nadpisz domyślne hasła i klucze z `docker-compose.yml` własnymi zmiennymi środowiskowymi (lub użyj poniższego wariantu dedykowanej instancji).

#### Dedykowana, odizolowana instancja produkcyjna (per uczelnia)

Skrypt `tools/provision_tenant.py` generuje losowe sekrety (`PK_SECRET_KEY`, `PK_INTERNAL_EVENT_TOKEN`, osobne hasła dla ról `pk_owner`, `pk_app` i `pk_audit`) oraz zapisuje konfigurację do pliku `.env.tenant-<nazwa>` (ignorowanego przez Git):

```bash
python tools/provision_tenant.py --tenant uczelnia_a --port 8082
docker compose -p pk-tenant-uczelnia_a --env-file .env.tenant-uczelnia_a -f docker-compose.tenant.yml up -d --build
```

Aby załadować zestaw danych demonstracyjnych dla nowej instancji, dodaj flagę `--demo` do polecenia `provision_tenant.py` (wygenerowane hasło kont demonstracyjnych zapisze się lokalnie w pliku `.env.tenant-<nazwa>`).

Zatrzymanie instancji:

```bash
docker compose -p pk-tenant-uczelnia_a --env-file .env.tenant-uczelnia_a -f docker-compose.tenant.yml stop
```

### 3. Uruchomienie lokalne ze źródeł (Windows x64)

1. Pobierz binaria **PostgreSQL 17.12 (Windows x64)** i umieść katalogi `bin/`, `lib/`, `share/` w `vendor/pgsql/`.
2. Utwórz środowisko wirtualne, zainstaluj zależności i uruchom aplikację:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start.py
```

Dostępne tryby uruchomienia ze źródeł:
- `python start.py` lub `Uruchom.bat` — okno startowe (tryb lokalny, serwer LAN dla zespołu lub połączenie klienckie z istniejącym serwerem).
- `python start.py --web 8000` — uruchomienie samego serwera HTTP z portalem WWW na porcie `8000`.
- `python start.py --restore "sciezka\do\kopii.zip"` — odtworzenie bazy PostgreSQL i załączników z archiwum kopii zapasowej (po zamknięciu serwera) z weryfikacją sum SHA-256.

#### Budowa przenośnego pakietu Windows x64 (`.exe` + ZIP)

Wymaga obecności `vendor/pgsql/` (oraz opcjonalnie `vendor/cloudflared/cloudflared.exe`):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe build_portable.py
```

Gotowy pakiet powstaje w katalogu `dist/`.

---

## Testy i weryfikacja

```powershell
# Pełna regresja rdzenia i portalu na PostgreSQL 17
.\.venv\Scripts\python.exe start.py --test

# Testy kontraktowe mikroserwisów i przepływu zdarzeń Kafka (bez wymogu Dockera)
.\.venv\Scripts\python.exe tools/test_microservices.py

# Powtarzalne benchmarki optymalizacji SQL (indeks częściowy INCLUDE, przepisanie SELECT, projekcja)
.\.venv\Scripts\python.exe start.py --benchmark
.\.venv\Scripts\python.exe start.py --benchmark-query
.\.venv\Scripts\python.exe start.py --benchmark-denormalization
```

Potok ciągłej integracji CI (testy rdzenia, kontrakty mikroserwisów, skan bezpieczeństwa `Bandit` i `pip-audit`, walidacja manifestów oraz budowa obrazów Docker) zdefiniowano w [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## Struktura repozytorium i dokumentacja techniczna

| Ścieżka | Zawartość |
| --- | --- |
| `admissions/` | Modele domenowe, migracje PostgreSQL, strategie punktacji (`domain.py`), transakcje (`services.py`), API DRF i producent zdarzeń Kafka. |
| `web/` | Responsywny portal WWW (Django Templates + HTMX + Alpine.js) dla gościa, kandydata i komisji. |
| `desktop/` | Aplikacja desktopowa PySide6 (Qt) dla administratora i uruchamiania serwera LAN. |
| `microservices/` | Niezależne obrazy i kod usług: `api-gateway`, `client-service`, `admissions-service`, `notification-audit-service`. |
| `database/` | DDL (`schema.sql`), model 6NF (`models/model-6nf.sql`), zapytania kontrolne (`queries.sql`), benchmarki (`benchmark*.py`, `benchmark_date.sql`) i instrukcje DBA ([`database/README.md`](database/README.md), [`database/ADMINISTRACJA.md`](database/ADMINISTRACJA.md)). |
| `architecture/` | Dokumentacja architektury, wdrożenia klient-serwer, mikroserwisów, testowania oraz diagramy PlantUML ([`architecture/ARCHITEKTURA-MIKROSERWISY.md`](architecture/ARCHITEKTURA-MIKROSERWISY.md), [`architecture/KLIENT-SERWER.md`](architecture/KLIENT-SERWER.md)). |
| `tools/` | Narzędzia provisioningowe (`provision_tenant.py`), testy kontraktowe i smoke (`test_microservices.py`, `e2e_smoke.py`) oraz skrypty eksportu modelu. |
| `THIRD-PARTY.md` | Zestawienie licencji wykorzystanych komponentów zewnętrznych. |
