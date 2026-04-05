# Fusion 360 Addon Template

> Univerzalni vodic za izradu Fusion 360 addona bez ponavljanja istih gresaka.

---

## 1. Osnovni zivotni ciklus addona

Svaki Fusion 360 addon prati isti obrazac:

1. `run(context)`
2. registracija komande
3. dodavanje gumba u UI
4. `CommandCreatedHandler`
5. izrada dijaloga i inputa
6. `InputChangedHandler`
7. `ExecuteHandler`
8. `stop(context)`

Minimalna struktura:

```python
import adsk.core
import traceback

handlers = []


class CommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs

            on_execute = ExecuteHandler()
            cmd.execute.add(on_execute)
            handlers.append(on_execute)

            on_input_changed = InputChangedHandler()
            cmd.inputChanged.add(on_input_changed)
            handlers.append(on_input_changed)

            inputs.addTextBoxCommandInput(
                'info',
                'Info',
                'Minimalni template addona.',
                2,
                True
            )
        except Exception:
            adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())


class InputChangedHandler(adsk.core.InputChangedEventHandler):
    _updating = False

    def notify(self, args):
        if InputChangedHandler._updating:
            return

        InputChangedHandler._updating = True
        try:
            pass
        except Exception:
            adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())
        finally:
            InputChangedHandler._updating = False


class ExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            ui = adsk.core.Application.get().userInterface
            ui.messageBox('Addon radi.')
        except Exception:
            adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())


def run(context):
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        cmd_def = ui.commandDefinitions.itemById('MY_ADDON_CMD')
        if not cmd_def:
            cmd_def = ui.commandDefinitions.addButtonDefinition(
                'MY_ADDON_CMD',
                'My Addon',
                'Opis addona'
            )

        on_created = CommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        handlers.append(on_created)

        ws = ui.workspaces.itemById('CAMEnvironment')
        panel = ws.toolbarPanels.itemById('CAMManagePanel')

        ctrl = panel.controls.itemById('MY_ADDON_CMD')
        if not ctrl:
            panel.controls.addCommand(cmd_def)
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())


def stop(context):
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        ws = ui.workspaces.itemById('CAMEnvironment')
        panel = ws.toolbarPanels.itemById('CAMManagePanel')

        ctrl = panel.controls.itemById('MY_ADDON_CMD')
        if ctrl:
            ctrl.deleteMe()

        cmd_def = ui.commandDefinitions.itemById('MY_ADDON_CMD')
        if cmd_def:
            cmd_def.deleteMe()
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())
```

---

## 2. Redoslijed izrade novog addona

Kod svakog novog addona idi ovim redom:

1. Napravi `run()` i `stop()`.
2. Registriraj gumb u tocan workspace i panel.
3. Potvrdi da se gumb vidi.
4. Dodaj `CommandCreatedHandler`.
5. Otvori prazan dijalog.
6. Dodaj jedan testni input.
7. Dodaj `ExecuteHandler`.
8. Potvrdi da klik na OK radi.
9. Tek onda dodaj poslovnu logiku.

Pravilo:
Prvo stabilan addon skeleton, tek onda CAM/Fusion logika.

---

## 3. Greske koje se stalno ponavljaju

### 1. Handleri nisu spremljeni globalno

Ako handler nije u globalnom `handlers` popisu, Fusion ga moze otpustiti i event vise ne radi.

```python
handlers.append(on_created)
handlers.append(on_execute)
handlers.append(on_input_changed)
```

### 2. Krivi panel ili workspace ID

Ne koristiti izmisljene nazive. Uvijek koristiti stvarne Fusion ID-jeve.

Cesti primjeri:

```python
'CAMEnvironment'
'CAMManagePanel'
'CAMScriptsAddinsPanel'
'SolidScriptsAddinsPanel'
```

### 3. Nema `try/except` u `notify()`

Fusion cesto proguta exception bez korisne poruke. Svaki `notify()` mora biti omotan.

### 4. UI se mijenja bez reentrant guarda

Ako unutar `inputChanged` promijenis drugi input, mozes izazvati beskonacnu rekurziju i crash.

Uvijek koristiti guard:

```python
if _updating:
    return
```

### 5. Mijenjanje inputa prerano

U `CommandCreated` ne raditi kompleksne dinamicke promjene nad UI-jem ako nisu nuzne.
Najsigurnije je:

- kreirati inpute
- ostaviti default stanje
- dinamicke promjene raditi kasnije kroz `inputChanged`

### 6. Brisanje dropdown stavki od pocetka

Sigurno brisanje:

```python
for i in range(dd.listItems.count - 1, -1, -1):
    dd.listItems.item(i).deleteMe()
```

### 7. Poslovna logika se dodaje prerano

Nemoj odmah spajati CAM operacije, alate, presete i UI sinkronizaciju u prvom prolazu.
Prvo testiraj da addon lifecycle radi stabilno.

### 8. Palette HTML path s backslashevima

Na Windowsu `os.path.join()` vraca path s backslashevima (`\`).
Fusion 360 palette sustav ocekuje forward slashes, inace dobijamo `ERR_INVALID_URL`.

Uvijek normalizirati path:

```python
def _palette_html_path() -> str:
    base = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, 'palette', 'my_palette.html')
    return path.replace('\\', '/')
```

### 8b. Dijeljeni palette UI asseti

Ako addon ima i stvarni Fusion palette i lokalni browser preview, nemoj duplicirati CSS i JavaScript.

Praktican obrazac iz ovog projekta:

- glavni HTML entrypoint ostaje u `palette/audit_palette.html`
- zajednicki UI asseti zive uz njega:
  - `palette/audit_ui.css`
  - `palette/audit_ui.js`
- preview wrapper u `docs/preview.html` referencira iste assete preko relativnih putanja

Time dobivas:

- jedan izvor istine za stil i interakcije
- isti izgled u Fusionu i u VS Code/browser previewu
- manje regressija kad se mijenja UI

Preporuka:

- HTML entrypointi neka budu tanki
- shared render/filter/action logika neka bude u jednom JS fajlu
- mock podaci za preview neka ostanu u `docs/preview.html` ili zasebnom preview data fajlu, ne u Fusion runtime HTML-u

### 9. `dataclasses` modul ne radi u Fusion 360 embedded Pythonu

Fusion 360 koristi embedded Python okruzenje gdje `dataclasses.field()` baca `TypeError: 'str' object is not callable`.

Ne koristiti `@dataclass` ni `field()`. Koristiti plain Python klase s `__init__`:

```python
# NE RADITI:
from dataclasses import dataclass, field

@dataclass
class MyModel:
    items: list = field(default_factory=list)

# RADITI:
class MyModel:
    def __init__(self, items=None):
        self.items = items if items is not None else []
```

### 10. Kako otkriti stvarni native command ID

Ako znas da neka Fusion UI akcija postoji rucno, ali ne znas njen command ID, nemoj pogadati stringove naslijepo.

Pouzdaniji postupak:

1. napravi debug komandu koja slusa `commandStarting` i `commandCreated`
2. ukljuci trace na kratko vrijeme
3. rucno klikni trazenu akciju u Fusion UI-ju
4. zapisi:
   - `args.commandDefinition.id`
   - `args.commandDefinition.name`
   - trenutnu selekciju
5. tek nakon toga zovi taj command iz addona

Primjer iz ovog projekta:

- rucnim klikom na `Edit` nad CAM operacijom trace je otkrio runtime command ID `IronEditOperation`
- tek nakon toga je `OPEN` implementiran preko:

```python
cmd = ui.commandDefinitions.itemById('IronEditOperation')
if cmd:
    cmd.execute()
```

Pouka:

- `commandDefinitions` dump nije uvijek dovoljan
- neki commandovi se lakse otkriju tek kroz runtime event trace
- za CAM/Manufacture UI ovo je cesto bolji pristup od nagadanja `executeTextCommand(...)` stringova

### 11. Detekcija UI teme (light/dark)

`app.preferences.userInterfaceTheme` ne postoji, pravi put je `ui.generalPreferences.userInterfaceTheme`.

Vrijednosti: `1` = light, `2` = dark. Fusion vraca enum objekt i treba ga castati na `int` ili dohvatiti `.value`.

```python
def _get_ui_theme_payload():
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        gp = getattr(ui, 'generalPreferences', None)
        if gp is None:
            prefs = getattr(app, 'preferences', None)
            gp = getattr(prefs, 'generalPreferences', None) if prefs else None
        raw = getattr(gp, 'userInterfaceTheme', None) if gp else None
        if hasattr(raw, 'value'):
            raw = raw.value
        n = int(raw) if raw is not None else 1
        return {'themeRaw': n, 'isDark': n == 2}
    except Exception:
        return {'themeRaw': 1, 'isDark': False}
```

Na JS strani payload prima `themeRaw` (int) i `isDark` (bool):

```javascript
function applyTheme(themeRaw, isDark) {
    var resolved = (typeof isDark === 'boolean') ? (isDark ? 'dark' : 'light')
                   : (themeRaw === 1 ? 'light' : 'dark');
    document.body.setAttribute('data-theme', resolved);
}

applyTheme(result.themeRaw, result.isDark);
```

---

## 4. Preporuceni razvojni checklist

Prije nego kazes da je addon spreman, potvrdi:

- gumb se pojavljuje u pravom panelu
- klik na gumb otvara dijalog
- `OK` pokrece `execute`
- `stop()` brise UI elemente
- svi handleri su spremljeni u `handlers`
- svaki `notify()` ima `try/except`
- `inputChanged` ima reentrant guard
- dropdown/list UI se brise sigurno od kraja
- poslovna logika je dodana tek nakon stabilnog skeletona

---

## 5. Pravilo za svaki novi projekt

Ako kreces novi addon, prvo kopiraj minimalni template i provjeri samo ove tri stvari:

1. gumb postoji
2. dijalog se otvara
3. `execute` radi

Ako te tri stvari nisu stabilne, nemoj jos dodavati ostatak funkcionalnosti.

To je najjednostavniji nacin da se ne ponavljaju iste pocetne greske iz projekta u projekt.

---

## 6. CAM data patterns (operacije, folderi, alati)

Kod Manufacture/CAM addona najveci problem obicno nije UI nego dohvat stvarnih CAM podataka.
Ne pretpostavljati da su `operation`, `tool` i `folders/patterns` uvijek jednostavni ili dosljedni izmedu Fusion buildova.

### 1. Dohvat operacija: preferirati `setup.allOperations`

Kad postoji, `setup.allOperations` je najpouzdaniji nacin da dobijes sve operacije unutar setupa.

```python
def _collect_setup_operations(setup):
    ops = []
    seen = set()

    def _add_entity(entity):
        if not entity:
            return
        key = str(id(entity))
        if key in seen:
            return
        seen.add(key)
        ops.append(entity)

    try:
        coll = getattr(setup, 'allOperations', None)
        if coll and coll.count > 0:
            for i in range(coll.count):
                item = coll.item(i)
                op = adsk.cam.Operation.cast(item)
                _add_entity(op if op else item)
    except:
        pass

    return ops
```

Ako `allOperations` ne radi ili je prazan, tek onda radi rekurzivni fallback kroz `operations`, `folders` i `patterns`.

### 2. Ne tretirati sve stavke kao leaf operacije

U CAM stablu neke stavke u `operations` kolekciji nisu stvarne leaf operacije nego containeri:

- folderi
- patterni
- grupe
- nested structure elementi

Zato treba imati helper tipa:

```python
def _is_container_item(item):
    try:
        for attr in ['operations', 'folders', 'patterns']:
            coll = getattr(item, attr, None)
            if coll and hasattr(coll, 'count') and coll.count > 0:
                return True
    except:
        pass
    return False
```

Pravilo:

- ako je container, recurse
- ako nije container, tretiraj ga kao leaf operation

### 3. Tool number: koristiti best-effort fallbackove

Nemoj pretpostaviti da je `operation.tool.number` uvijek dostupan.
Broj alata treba traziti kroz vise fallbackova:

1. `operation.tool`
2. attr-i poput `number`, `toolNumber`, `numberId`, `id`
3. parametri operacije koji sadrze `tool` + `number`
4. po potrebi parsiranje iz imena operacije

Primjer:

```python
def _first_int_from_text(text):
    try:
        m = re.search(r'\d+', str(text))
        if m:
            return m.group(0)
    except:
        pass
    return ''


def _get_tool_number(operation):
    try:
        tool = operation.tool if (hasattr(operation, 'tool') and operation.tool) else None
        if tool:
            for attr in ['number', 'toolNumber', 'numberId', 'id']:
                try:
                    if not hasattr(tool, attr):
                        continue
                    value = getattr(tool, attr)
                    if callable(value):
                        value = value()
                    if hasattr(value, 'value'):
                        value = value.value
                    num = _first_int_from_text(value)
                    if num != '':
                        return num
                except:
                    pass

        if hasattr(operation, 'parameters'):
            params = operation.parameters
            for i in range(params.count):
                p = params.item(i)
                name = str(getattr(p, 'name', '')).lower()
                if 'tool' in name and ('number' in name or 'num' in name):
                    num = _first_int_from_text(getattr(p, 'expression', ''))
                    if num != '':
                        return num
    except:
        pass
    return ''
```

### 4. Tool type: ne oslanjati se samo na `tool.type`

`tool.type` ponekad radi, ali nije dovoljno za robustan addon.
Za prikaz tipa alata koristi vise izvora:

1. `tool.type`
2. `tool.description`
3. ciscenje enum-ish stringova u citljiv label

Ako `tool.type` vrati neupotrebljiv tekst, `tool.description` cesto sadrzi dovoljno informacija za UI label.

Prakticno pravilo:

- UI neka prikazuje "best effort"
- ne blokiraj addon ako alat nije potpuno identificiran
- fallback neka bude `T? - Unknown`, ali tek nakon vise pokusaja

### 5. Operation type: `strategy` je dobar pocetak, ali ne uvijek kraj

Za osnovni prikaz `operation.strategy` je dobar start.
Ali za drilling-family operacije cesto je korisno pogledati i:

- `tool.type`
- cycle-related parametre

Tako iz generickog `Drill` mozes dobiti precizniji tip:

- `Tap`
- `Ream`
- `Bore`
- `Thread Mill`
- `Drill - Peck`
- `Drill - Deep`

### 6. UI prikaz dugih naziva

Za tablice i liste:

- skrati duga imena za prikaz
- puni naziv stavi u tooltip
- ako tooltip nije pouzdan u tom Fusion buildu, dodaj read-only details box ispod tablice

Najprakticniji obrazac:

```python
def _truncate_name(name, n=15):
    if len(name) <= n:
        return name
    return name[:n] + '...'
```

### 7. `TableCommandInput` ogranicenja

Fusion `TableCommandInput` nije uvijek dosljedan kroz buildove.
Posebno:

- `minimumVisibleRows` moze baciti `RuntimeError: invalid value`
- `maximumVisibleRows` Fusion moze ignorirati
- tooltip support moze biti nedosljedan po celiji/inputu

Pravila:

- sve table sizing postavke stavljati u `try/except`
- ne oslanjati se na preciznu visinu tablice
- imati fallback layout ako tablica postane previse ogranicena

### 8. Debug recept za CAM metadata probleme

Kad ne znas gdje je podatak:

1. ispisi `operation.objectType`
2. provjeri postoji li `operation.tool`
3. prodi sve `operation.parameters`
4. trazi nazive koji sadrze:
   - `tool`
   - `feed`
   - `speed`
   - `cycle`
   - `type`
5. tek onda zakljuci koji Fusion property/param treba koristiti

Vazno:
u Fusion CAM API-ju je cesto sigurnije raditi probing + fallback nego pretpostavljati da property postoji i da radi jednako za sve operation tipove.
