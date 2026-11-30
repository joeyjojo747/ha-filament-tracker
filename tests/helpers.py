from app.bambu import TrayState


def tray(empty=False, serial=None, material="PLA", color="#000000", available=True, active=False):
    if empty:
        return TrayState(available=available, empty=True, serial=None, material="", color_hex="", name="", active=active)
    return TrayState(available=available, empty=False, serial=serial, material=material,
                     color_hex=color, name=f"{material}", active=active)


def kinds(actions):
    return [a.kind for a in actions]
