# Hangütemező – iskolai csengő

Webes felületről kezelhető iskolai csengőrendszer. Egy állandóan bekapcsolt gépen fut, amely az
iskola erősítőjére és hangszóróira kötve a beállított időpontokban lejátssza a csengőhangokat és a
zenéket. A gépet a helyi hálózatról, böngészőből lehet kezelni.

Ez a változat [Szalontai István (pisti72)](https://github.com/pisti72) **Audio Scheduler**
programjának ([pisti72/audio-scheduler](https://github.com/pisti72/audio-scheduler))
továbbfejlesztése, iskolai használatra. Köszönet az eredeti szerzőnek.

## Mit tud?

- Csengetési rendek: hét napjai szerint ismétlődő csengetések, több csengetési rend (pl. Normál, Rövidített)
- Csengetési rend készítő: az órák kezdete, hossza és a szünetek alapján kiszámolja a csengetéseket
- Iskolai naptár: tanév, ünnepnapok automatikusan (internet nélkül), szombati munkanapok, más csengetési rend egyes napokra
- Egyszeri lejátszás egy adott napon (pl. ünnepség)
- Csengő és zene: a csengő elsőbbséget kap, a zene utána folytatódik
- Kapcsolók: „Csengők szüneteltetése” és „Minden némítása”, időtartammal
- Azonnali lejátszás a hangszórókon (pl. tűzriadó-teszt)
- Felhasználók két szerepkörrel: Admin és Kezelő (pl. titkárság, portás)
- Automatikus biztonsági mentések, teljes mentés és visszaállítás gépcseréhez, CSV export/import
- Magyar és angol felület, beépített Súgó
- A működéséhez nincs szükség internetre
- Linuxon fut; a telepítési leírás Ubuntu 24.04-hez készült, de más disztribúción (pl. Fedora) is beüzemelhető
- Szünetzene „a következő csengetésig”: a zene a szünet hosszához igazodik

📄 **[A funkciók áttekintése képekkel (PDF, 3 oldal)](docs/Hangutemezo-funkciok.pdf)**

![Vezérlőpult](docs/kepek/vezerlopult.png)

## Telepítés

👉 **[TELEPITES.md](TELEPITES.md)** – lépésről lépésre: mi kell hozzá, a gép beállítása,
a telepítés, az első belépés és az ellenőrzés.

Röviden (Ubuntu 24.04 asztali változat):

```bash
sudo apt install -y git
git clone https://github.com/tamasczeh/audio-scheduler.git ~/audio-scheduler
cd ~/audio-scheduler
./install.sh
```

Ezután böngészőben: `http://localhost:5000` – első belépés: **admin / admin** (azonnal változtasd meg).

## Használat

A program felületén a **Súgó** menüpont röviden elmagyarázza az összes funkciót.

---

## English

**Hangütemező** is a school bell system with a web interface, an enhanced edition of
[Audio Scheduler](https://github.com/pisti72/audio-scheduler) by István Szalontai (pisti72).
It runs on an always-on computer connected to the school's amplifier and plays bells and
music at scheduled times.

Features: weekly schedule lists, a schedule builder, a school calendar (school years, Hungarian
public holidays computed offline, Saturday workdays), one-off plays, bell priority over music,
pause/mute switches, play-now on the speakers, Admin and Operator users, automatic backups and a
full backup for moving to a new computer, Hungarian and English interface with built-in help.

Installation (Ubuntu 24.04 Desktop): see [TELEPITES.md](TELEPITES.md) (in Hungarian) – in short,
clone the repository and run `./install.sh`, then open `http://localhost:5000`
(first login `admin` / `admin`).
