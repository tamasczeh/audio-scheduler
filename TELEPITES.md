# Telepítési útmutató – Hangütemező (iskolai csengő)

Ez a leírás egy új, üres gépre telepíti a programot, úgy, hogy az iskola
hangosítását (erősítő + hangszórók) szólaltassa meg. Programozói tudás nem kell,
de néhány parancsot be kell írni a Terminálba (a parancsokat másold be pontosan).

> A program indulása után a felületen a **Súgó** menüpontban találod a használat
> leírását. Ez a fájl csak a telepítésről szól.

---

## 1. Mi kell hozzá?

**Gép**
- Egy asztali PC vagy mini PC, amely egész nap be van kapcsolva (régebbi irodai gép is megfelel,
  pl. Dell OptiPlex). Elég 4 GB memória és 20 GB szabad hely.
- **Hangkimenet** (3,5 mm-es jack vagy line out), amelyet egy kábel köt össze az iskola erősítőjével.
- **Hálózati kábel** a helyi hálózathoz. Ajánlott, hogy a gép mindig ugyanazt az IP-címet kapja
  (ezt a rendszergazda a routerben/DHCP-ben tudja beállítani), mert más gépekről ezen a címen
  érhető el a program.

**Rendszer**
- **Ubuntu 24.04 LTS asztali változat** (Desktop). Szerver változat nem jó, mert ott nincs
  hangrendszer.
- Internet csak a telepítéshez kell. Utána a program internet nélkül is teljesen működik
  (az ünnepnapokat is magától számolja).

**Amit a telepítő magától feltesz** (csak tájékoztatásul):
- rendszercsomagok: `python3`, `python3-venv`, `python3-pip`, `python3-dev`, `build-essential`,
  `cmake`, `libsdl2-dev`, `libsdl2-mixer-dev`, `libsdl2-image-dev`, `libsdl2-ttf-dev`,
  `libportmidi-dev`, `libasound2-dev`, `git`, `curl`, `wget`
- Python-csomagok (a program saját mappájába, a rendszert nem érinti): Flask, Flask-SQLAlchemy,
  Flask-Migrate, SQLAlchemy, Werkzeug, pygame, gunicorn, python-dotenv – a pontos, kipróbált
  verziók a `requirements.txt` fájlban vannak.

---

## 2. Az Ubuntu telepítése

1. Telepítsd az Ubuntu 24.04 asztali változatát a szokásos módon.
2. Felhasználónak adj egy egyszerű nevet, pl. `csengo`, és egy erős jelszót (ezt jegyezd fel).
3. Időzóna: **Budapest**. Nyelv lehet magyar.
4. A telepítés után futtasd a frissítéseket (Szoftverfrissítő), majd indítsd újra a gépet.

---

## 3. A gép beállítása (Beállítások alkalmazás)

Ezek nélkül a csengő nem megbízható, ezért mindegyik fontos.

| Mit | Hol | Mire állítsd |
|---|---|---|
| Automatikus bejelentkezés | Beállítások → Rendszer → Felhasználók | **Be** – a hang csak bejelentkezett felhasználónál működik |
| Képernyőzár | Beállítások → Adatvédelem és biztonság → Képernyőzár | **Be** – bejelentkezés után a képernyő lezár, így illetéktelen nem fér hozzá |
| Automatikus felfüggesztés | Beállítások → Energiagazdálkodás | **Ki** – alvó gépen nem szól a csengő |
| Hangkimenet | Beállítások → Hang → Kimenet | a **vonali/analóg kimenet** (amelyikre az erősítő csatlakozik), hangerő **100%** |
| Dátum és idő | Beállítások → Rendszer → Dátum és idő | **Automatikus** (a pontos időhöz) |

**BIOS (ajánlott):** állítsd be, hogy áramszünet után a gép magától bekapcsoljon
(Dellnél: *Power Management → AC Recovery → Power On*).

---

## 4. A program telepítése

Nyisd meg a **Terminált** (Ctrl + Alt + T), és írd be egymás után:

```bash
sudo apt install -y git
git clone https://github.com/tamasczeh/audio-scheduler.git ~/audio-scheduler
cd ~/audio-scheduler
./install.sh
```

- A telepítő kéri a gép jelszavát (a `sudo` miatt) – ilyenkor a beírt karakterek nem látszanak, ez normális.
- Felteszi a szükséges csomagokat, majd megkérdezi, hogy szolgáltatásként telepítse-e a programot.
  Nyomj **Entert** (igen). Ettől kezdve a program a gép minden indulásakor magától elindul.
- A végén egy összefoglaló jelenik meg; ha `active (running)` szerepel benne, a program fut.

---

## 5. Első belépés

1. Nyiss egy böngészőt a csengőgépen, és írd be: **http://localhost:5000**
   Más gépről (ugyanazon a hálózaton): **http://A-CSENGŐGÉP-IP-CÍME:5000**
   Az IP-címet a Terminálban a `hostname -I` parancs mutatja meg (az első szám).
2. Felhasználónév: **admin**, jelszó: **admin**
3. **Azonnal változtasd meg a jelszót:** Beállítások → *Saját bejelentkezési adataim*.

---

## 6. Beállítás

**Ha egy másik gépről költözöl:** a régi gépen Beállítások → *Teljes mentés letöltése*,
az új gépen Beállítások → *Visszaállítás teljes mentésből…*. Ez mindent áthoz
(csengetési rendek, naptár, hangfájlok, felhasználók). Ezután a 7. pont ellenőrzése jön.

**Ha most kezded:**
1. Vezérlőpult → *Hangfájl feltöltése*: töltsd fel a becsengő, kicsengő (és ha kell, jelző) hangot.
2. *Csengetési rend készítő*: add meg az órák kezdetét, hosszát és a szüneteket.
3. Naptár: add meg a tanévet (az ünnepnapok maguktól bekerülnek).
4. Beállítások → *Felhasználók*: ha kell, hozz létre Kezelő felhasználót (pl. a titkárságnak).

---

## 7. Ellenőrzés

- A felső sávban **„Hang rendben”** (zöld pont) látszik.
- Válassz egy hangot, és nyomd meg a **🔊 Hangszórókon** gombot: szólnia kell az iskola hangszóróin.
  Ha nem szól, nézd meg a kábelt, az erősítőt és a 3. pont *Hangkimenet* beállítását.
- Indítsd újra a gépet: bejelentkezés után a program magától elindul, és a „Hang rendben” újra zöld.

---

## Hasznos parancsok (Terminálban)

```bash
systemctl --user status audio-scheduler      # fut-e a program
systemctl --user restart audio-scheduler     # újraindítás
journalctl --user -u audio-scheduler -n 50   # utolsó üzenetek
```

**Frissítés új változatra:**
```bash
cd ~/audio-scheduler
git pull
venv/bin/pip install -r requirements.txt
systemctl --user restart audio-scheduler
```
Frissítés előtt érdemes teljes mentést letölteni (Beállítások).

**Elfelejtett admin jelszó:**
```bash
cd ~/audio-scheduler
venv/bin/python reset_password.py admin
```
Kéri az új jelszót kétszer. (Ha az adott név nem létezik, adminként létrehozza.)

---

## Hibaelhárítás

| Probléma | Teendő |
|---|---|
| A felső sáv „Hang” piros | Kábel, erősítő; Beállítások → Hang → Kimenet. Be van-e jelentkezve a felhasználó (automatikus bejelentkezés)? |
| Más gépről nem érhető el | Ugyanazon a hálózaton vagy-e? Ha be van kapcsolva a tűzfal: `sudo ufw allow 5000/tcp` |
| A program nem fut | `systemctl --user restart audio-scheduler`, majd `journalctl --user -u audio-scheduler -n 50` |
| Rossz időben szól | Beállítások → Rendszer → Dátum és idő: automatikus, időzóna Budapest |

**Biztonság:** a program titkosítatlan (http) kapcsolatot használ, ezért csak az iskola belső
hálózatán legyen elérhető, internet felől ne.

---

*A program eredeti szerzője: Szalontai István ([pisti72/audio-scheduler](https://github.com/pisti72/audio-scheduler)).
Ez a továbbfejlesztett változat iskolai használatra készült.*
