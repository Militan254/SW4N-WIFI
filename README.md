SW4N WIFI — Linux Captive Portal & Payable Hotspot

SW4N WIFI is a self-hosted Linux Wi-Fi hotspot and captive portal billing system built with Python (Flask), hostapd, dnsmasq, and iptables. It enables automated internet access provisioning via M-Pesa STK Push (Safaricom Daraja API), redeemable voucher codes, and multi-device session management.

## Screenshots

### Captive Portal Login & Payment Page
![Captive Portal](screenshots/WhatsApp Image 2026-12-25 at 2.34.36 PM(2).jpeg)
![Captive Portal](screenshots/WhatsApp Image 2026-12-25 at 2.34.36 PM(1).jpeg)
### Admin Dashboard & M-Pesa Configuration
![Admin Dashboard](screenshots/Screenshot From 2026-12-25 14-32-47.png)

Features

• Automated Captive Portal: Intercepts unauthenticated client traffic using iptables NAT/firewall rules and redirects connected users to a clean payment & login page.
• M-Pesa Daraja Integration: Supports automated STK Push payments for both PayBill (CustomerPayBillOnline) and Till / Buy Goods (CustomerBuyGoodsOnline) in Sandbox or Live environments.
• Voucher & Multi-Device Support: Users can redeem generated voucher codes or link multiple devices under an active package.
• SMS Notifications: Optional integration with Africa's Talking to automatically send payment confirmations and voucher codes via SMS.
• Web Admin Dashboard: Configure M-Pesa API keys, switch between Sandbox and Live modes, manage pricing packages, view transactions, and update SMS settings directly from the browser.
• Systemd Services & Channel Watchdog: Runs reliably on boot (sw4n-wifi.service) with an automated systemd timer (sw4n-watch.timer) that keeps the virtual AP channel synced with the upstream Wi-Fi interface.

Project Structure

Hide Code
Download diagram SVG
ASCII
SW4N-WIFI/
├── app.py          # Flask backend, M-Pesa STK Push integration, SQLite session manager & admin panel
├── install.sh      # Automated installer for dependencies, /opt/sw4n setup, and systemd services
├── net.sh          # Virtual AP creation, IP forwarding, iptables firewall chains & traffic rules
├── watch.sh        # Channel-sync watchdog script to prevent AP drops when upstream Wi-Fi changes channels
└── templates/      # HTML templates for the user captive portal and admin dashboard
Use code with caution.

Requirements

• Operating System: Debian, Ubuntu, or Kali Linux (with systemd)
• Hardware: A wireless adapter supporting simultaneous AP (Access Point) + Managed mode (ap1 + wlan0), or a dedicated Wi-Fi adapter alongside an active internet uplink
• System Packages: python3, python3-flask, python3-requests, hostapd, dnsmasq, iptables, iproute2, iw, rfkill (installed automatically by install.sh)

Quick Installation

1. Clone the repository:bash
git clone https://github.com
cd SW4N-WIFI
Use code with caution.
2. Run the automated installer:bash
sudo bash install.sh
Use code with caution.
(You will be prompted to create an 8+ character alphanumeric password for the Admin Dashboard.)
3. Configure M-Pesa & Packages:
	• Connect a device to the SW4N WIFI hotspot (or visit the local portal IP in your browser).
	• Navigate to /admin and log in with the admin password you set during installation.
	• Enter your Safaricom Daraja credentials (Consumer Key, Consumer Secret, Passkey, and Shortcode/Till) and optional Africa's Talking SMS credentials.

Service Management

bash
# Check hotspot service status
sudo systemctl status sw4n-wifi

# Restart hotspot service
sudo systemctl restart sw4n-wifi

# View live logs
sudo journalctl -u sw4n-wifi -f
Use code with caution.

Disclaimer

This software is intended for lawful hotspot management, educational purposes, and authorized network deployments. Ensure compliance with local telecommunications regulations and Safaricom Daraja API terms of service when operating in a production environment.
