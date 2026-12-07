# Spectra

A four-day calendar dashboard for a [Pimoroni Inky Impression 7.3"](https://shop.pimoroni.com/products/inky-impression-7-3) e-ink display on a Raspberry Pi.

![Preview coming soon](preview.png)

## Hardware

- Raspberry Pi (tested on a Pi Zero 2 W)
- Pimoroni Inky Impression 7.3"

## Setup

### 1. Install the Inky library

Check out the [Pimoroni getting started guide](https://learn.pimoroni.com/article/getting-started-with-inky-impression), or run:

```bash
sudo apt update && sudo apt upgrade
git clone https://github.com/pimoroni/inky
cd inky
./install.sh
sudo reboot
```

Partial refreshes require a Spectra 6 Inky display and Pimoroni's Inky library 2.7.0 or newer. Version 2.7.1 or newer is recommended for the 7.3-inch Spectra 6 panel. Other Inky models or older drivers continue to use full-screen refreshes.

### 2. Get Spectra + dependencies

```bash
git clone https://github.com/maxzwerin/spectra.git
cd spectra
source ~/.virtualenvs/pimoroni/bin/activate
pip install -r requirements.txt
```

### 3. Get your calendar links

1. Open [Google Calendar](https://calendar.google.com) on a computer, click the gear icon, then **Settings**.
2. Under **Settings for my calendars**, click the calendar you want.
3. Scroll to **Integrate calendar** and copy the **Secret address in iCal format**. It ends in `basic.ics`.
4. Repeat for each calendar you want to show.

> [!Caution]
> **Treat these links like passwords.** Anyone with the link can read that calendar. Don't share or commit them.

### 4. Configure

```bash
sudo apt install vim
cp config.example.py config.py
vim config.py
```

```python
# config.py
CLOCK_24H = False      # False: 9:30am   True: 09:30
CHECK_MINUTES = 60     # how often to check for changes
FULL_REFRESH_EVERY = 20  # full refresh after this many partial-region updates; 0 disables

# colors: blue, green, red, yellow, black
ICS_FEEDS = [
    {"name": "Work",   "url": "https://calendar.google.com/calendar/ical/.../private-xxxx/basic.ics", "color": "blue"},
    {"name": "Family", "url": "https://calendar.google.com/calendar/ical/.../private-yyyy/basic.ics", "color": "red"},
]
```

The dashboard uses partial refreshes when pixel changes are confined to one or two day columns. Startup, manual refreshes, date-window changes, header/layout changes, broader updates, and the configured periodic interval trigger a full refresh.

### 5. Run it

```bash
python main.py
```

If all goes well, nothing prints and the display updates.

### 6. Start on boot

Install it as a systemd service:

```bash
sed "s/USER/$(whoami)/g" calendar.service | sudo tee /etc/systemd/system/calendar.service
sudo systemctl daemon-reload
sudo systemctl enable --now calendar
```

Check that it's running:

```bash
systemctl status calendar
```

> [!Note]
> If your project folder, username, or virtual environment path differ from `~/inky/spectra`, `USER`, and `~/.virtualenvs/pimoroni`, edit `calendar.service` to match.
