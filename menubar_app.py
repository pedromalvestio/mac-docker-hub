"""Mac Tablet Deck — app da barra de menus (rumps)."""
import os
import subprocess
import sys
import webbrowser

import rumps
from AppKit import NSApplication, NSPasteboard, NSPasteboardTypeString

import outlook_notifs
import server


def _resource_dir():
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return sys._MEIPASS
        return os.environ.get("RESOURCEPATH") or os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


ASSETS = os.path.join(_resource_dir(), "assets")
ICON_ON = os.path.join(ASSETS, "menubar_on.png")
ICON_OFF = os.path.join(ASSETS, "menubar_off.png")


def copy_to_clipboard(text):
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.setString_forType_(text, NSPasteboardTypeString)


class DeckMenuBarApp(rumps.App):
    def __init__(self):
        super().__init__("Mac Tablet Deck", title=None, icon=ICON_OFF, template=True, quit_button=None)
        self.last_error = None
        self.copy_feedback = False

        self.status_item = rumps.MenuItem("○ Parado")
        self.url_item = rumps.MenuItem("—", callback=self.copy_url)
        self.metrics_item = rumps.MenuItem("CPU N/D · N/D · RAM N/D")
        self.outlook_item = rumps.MenuItem("Outlook: sem alertas")
        self.open_item = rumps.MenuItem("Abrir no navegador", callback=self.open_browser)
        self.prefs_item = rumps.MenuItem("Preferências…", callback=self.open_preferences)
        self.edit_item = rumps.MenuItem("Editar botões…", callback=self.edit_buttons)
        self.diag_item = rumps.MenuItem("Diagnóstico Outlook", callback=self.outlook_diagnostic)
        self.toggle_item = rumps.MenuItem("Iniciar servidor", callback=self.toggle)
        self.restart_item = rumps.MenuItem("Reiniciar servidor", callback=self.restart)
        self.quit_item = rumps.MenuItem("Sair", callback=self.quit)

        self.menu = [
            self.status_item, self.url_item, self.metrics_item, self.outlook_item, None,
            self.open_item, self.prefs_item, self.edit_item, self.diag_item, None,
            self.toggle_item, self.restart_item, None,
            self.quit_item,
        ]
        self.metrics_timer = rumps.Timer(lambda _: self.refresh_menu(), 3)
        self.metrics_timer.start()

    # --- estado ---
    def start(self):
        res = server.start_server()
        self.last_error = None if res.get("ok") else res.get("error", "Erro desconhecido")
        self.refresh_menu()

    def stop(self):
        server.stop_server()
        self.last_error = None
        self.refresh_menu()

    def refresh_outlook(self, st):
        ol = st.get("outlook") or {}
        status = ol.get("status") or {}
        if not status.get("ok"):
            if status.get("last_check") is None:
                self.outlook_item.title = "Outlook: a iniciar…"
            else:
                self.outlook_item.title = "Outlook: sem permissão (Diagnóstico Outlook)"
        elif ol.get("unseen"):
            self.outlook_item.title = f"Outlook: {ol['unseen']} novos"
        else:
            self.outlook_item.title = "Outlook: sem alertas"
        nxt = (st.get("calendar") or {}).get("next")
        if nxt and status.get("ok"):
            self.outlook_item.title += f" · próxima: {nxt}"

    def refresh_menu(self):
        st = server.get_status()
        self.refresh_outlook(st)
        running = st["running"]
        wanted_icon = ICON_ON if running else ICON_OFF
        if self.icon != wanted_icon:
            self.icon = wanted_icon
            self.template = True
        if running:
            self.status_item.title = f"● Ativo — porta {st['port']}"
            self.url_item.title = "Endereço copiado ✓" if self.copy_feedback else st["urls"]["lan"]
            self.url_item.set_callback(self.copy_url)
            m = st["metrics"]
            cpu = f"{m['cpu_pct']:.0f}%" if m.get("cpu_pct") is not None else "N/D"
            temp = f"{m['cpu_temp_c']:.0f}°C" if m.get("cpu_temp_c") is not None else "N/D"
            ram = f"{m['ram_pct']:.0f}%" if m.get("ram_pct") is not None else "N/D"
            self.metrics_item.title = f"CPU {cpu} · {temp} · RAM {ram}"
            self.open_item.set_callback(self.open_browser)
            self.prefs_item.set_callback(self.open_preferences)
            self.toggle_item.title = "Parar servidor"
        else:
            self.status_item.title = f"⚠ {self.last_error}" if self.last_error else "○ Parado"
            self.url_item.title = "—"
            self.url_item.set_callback(None)
            self.metrics_item.title = "CPU N/D · N/D · RAM N/D"
            self.open_item.set_callback(None)
            self.prefs_item.set_callback(None)
            self.toggle_item.title = "Tentar novamente" if self.last_error else "Iniciar servidor"

    # --- callbacks ---
    def copy_url(self, _):
        st = server.get_status()
        if not st["running"]:
            return
        copy_to_clipboard(st["urls"]["lan"])
        self.copy_feedback = True
        self.url_item.title = "Endereço copiado ✓"

        def done(timer):
            timer.stop()
            self.copy_feedback = False
            self.refresh_menu()

        rumps.Timer(done, 2).start()

    def open_browser(self, _):
        st = server.get_status()
        if st["running"]:
            webbrowser.open(st["urls"]["local"])

    def open_preferences(self, _):
        st = server.get_status()
        if st["running"]:
            webbrowser.open(f"http://127.0.0.1:{st['port']}/settings")

    def edit_buttons(self, _):
        subprocess.run(["open", "-t", server.CONFIG_PATH])

    def outlook_diagnostic(self, _):
        res = outlook_notifs.write_diagnostic(os.path.dirname(server.CONFIG_PATH))
        if not res.get("ok"):
            msg = res.get("error", "Erro desconhecido")
            if "Acesso total ao disco" in msg:
                msg += ("\n\nAjustes do Sistema › Privacidade e Segurança › Acesso total ao disco "
                        "› ative 'Mac Tablet Deck'. Depois saia e abra o app de novo.")
                subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"])
            rumps.alert("Diagnóstico Outlook", msg)
            return
        if res.get("warning"):
            rumps.alert("Diagnóstico Outlook", "Leitura OK.\n\n" + res["warning"])
            return
        lines = [
            "Leitura OK ✓",
            f"Notificações do Outlook guardadas: {res.get('outlook_records', 0)}",
            f"Última: {res.get('latest_delivered', '—')}",
            f"Título/texto legíveis: {'sim' if res.get('latest_has_title') else 'não'}",
        ]
        rumps.alert("Diagnóstico Outlook", "\n".join(lines))

    def toggle(self, _):
        if server.is_running():
            self.stop()
        else:
            self.start()

    def restart(self, _):
        server.stop_server()
        self.start()

    def quit(self, _):
        server.stop_server()
        rumps.quit_application()


def main():
    NSApplication.sharedApplication().setActivationPolicy_(1)  # accessory: sem ícone no Dock
    app = DeckMenuBarApp()
    app.start()
    app.run()


if __name__ == "__main__":
    main()
