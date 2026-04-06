import adsk.core
import adsk.cam
import json
import os
import re
import traceback

handlers = []

MAX_RPM = 20000.0
CMD_ID = 'MAX_SPINDLE_SPEED_ADJUSTMENT_SCRIPT_CMD'
CMD_NAME = 'Max Spindle Speed Adjustment'
CMD_DESCRIPTION = 'Preview and adjust spindle speed and feedrates above the maximum RPM.'
TABLE_INPUT_ID = 'operationsTable'
SUMMARY_INPUT_ID = 'summaryBox'
INFO_INPUT_ID = 'infoBox'
APPLY_ALL_INPUT_ID = 'applyAllButton'
EXPORT_JSON_INPUT_ID = 'exportJsonButton'
SETUP_FILTER_INPUT_ID = 'setupFilterDropdown'
NAME_PREVIEW_LEN = 18
TABLE_VISIBLE_ROWS = 15

_NUMBER_ONLY_RE = re.compile(r'^\s*[\d.eE+\-]+\s*$')
_NUMBER_WITH_UNIT_RE = re.compile(r'^\s*([\d.eE+\-]+)\s*([A-Za-z°µμ/%].*?)\s*$')
_SCALED_EXPRESSION_RE = re.compile(r'^\s*([\d.eE+\-]+)\s*\*\s*(.+?)\s*$')
_VIOLATIONS_CACHE = []
_VISIBLE_VIOLATIONS_CACHE = []
_ROW_ACTIONS = {}
_SUPPORTED_FEED_PARAMS = {
    'tool_feedCutting': 'Cutting Feedrate',
    'tool_feedLeadIn': 'Lead-In Feedrate',
    'tool_feedLeadOut': 'Lead-Out Feedrate',
    'tool_feedPerTooth': 'Feed per Tooth',
    'tool_feedPlunge': 'Plunge Feedrate',
    'tool_feedPlungeRel': 'Plunge Feed per Revolution',
    'tool_feedRamp': 'Ramp Feedrate',
    'tool_feedTransition': 'Transition Feedrate',
}


def _get_app():
    return adsk.core.Application.get()


def _get_ui():
    return _get_app().userInterface


def _get_cam(app):
    """Return CAM product or None."""
    try:
        products = app.activeDocument.products
        product = products.itemByProductType('CAMProductType')
        if product is None:
            return None
        return adsk.cam.CAM.cast(product)
    except Exception:
        return None


def _all_operations(cam):
    """Iterate all operations from all setups."""
    for i in range(cam.setups.count):
        setup = cam.setups.item(i)
        for j in range(setup.allOperations.count):
            yield setup, setup.allOperations.item(j)


def _scale_expression(expr, factor):
    """Scale only plain numeric values, with or without units."""
    if not expr:
        return None

    text = str(expr).strip()
    if not text:
        return None

    if not (_NUMBER_WITH_UNIT_RE.match(text) or _NUMBER_ONLY_RE.match(text)):
        return None

    return '{:.6f} * {}'.format(factor, text)


def _truncate_name(name):
    if len(name) <= NAME_PREVIEW_LEN:
        return name
    return '{}...'.format(name[:NAME_PREVIEW_LEN])


def _format_rpm(rpm):
    return '{:.2f}'.format(float(rpm))


def _format_decimal(value):
    return '{:.2f}'.format(float(value))


def _format_correction(factor):
    return _format_decimal(factor)


def _format_expression_for_ui(expr):
    if not expr:
        return ''

    text = str(expr).strip()
    scaled_match = _SCALED_EXPRESSION_RE.match(text)
    if scaled_match:
        return '{} * {}'.format(
            _format_decimal(scaled_match.group(1)),
            _format_expression_for_ui(scaled_match.group(2))
        )

    match = _NUMBER_WITH_UNIT_RE.match(text)
    if match:
        return '{} {}'.format(_format_decimal(match.group(1)), match.group(2).strip())

    if _NUMBER_ONLY_RE.match(text):
        return _format_decimal(text)

    return text


def _is_feed_param(param):
    try:
        return param.name in _SUPPORTED_FEED_PARAMS
    except Exception:
        return False


def _feed_label(param_name):
    return _SUPPORTED_FEED_PARAMS.get(param_name, param_name)


def _first_int_from_text(text):
    try:
        if text is None:
            return ''
        match = re.search(r'\d+', str(text))
        if match:
            return match.group(0)
    except Exception:
        pass
    return ''


def _get_operation_tool(op):
    try:
        tool = getattr(op, 'tool', None)
        if tool:
            return tool
    except Exception:
        pass

    try:
        tool_param = op.parameters.itemByName('tool_number')
        if tool_param:
            return tool_param
    except Exception:
        pass
    return None


def _tool_number(op):
    tool = _get_operation_tool(op)
    if tool is not None:
        for attr in ('number', 'toolNumber', 'numberId', 'id'):
            try:
                if not hasattr(tool, attr):
                    continue
                value = getattr(tool, attr)
                if callable(value):
                    value = value()
                if hasattr(value, 'value'):
                    value = value.value
                number = _first_int_from_text(value)
                if number:
                    return number
            except Exception:
                pass

    try:
        params = op.parameters
        for i in range(params.count):
            param = params.item(i)
            name = str(getattr(param, 'name', '')).lower()
            if 'tool' in name and ('number' in name or 'num' in name):
                number = _first_int_from_text(getattr(param, 'expression', ''))
                if number:
                    return number
    except Exception:
        pass

    try:
        name = str(getattr(op, 'name', ''))
        match = re.search(r'\bT\s*(\d+)\b', name, re.IGNORECASE)
        if match:
            return match.group(1)
    except Exception:
        pass
    return '?'


def _tool_type_from_description(description):
    if not description:
        return ''

    text = str(description).strip()
    if not text:
        return ''

    match = re.search(r'[Ø∅]\s*[0-9]+(?:\.[0-9]+)?\s*"?\s*([A-Za-z][A-Za-z0-9 _-]*)', text)
    if match:
        text = match.group(1).strip()
    else:
        text = re.sub(r'^[#\d\-\s]+', '', text).strip()

    text = re.sub(r'\s*\(.*\)\s*$', '', text).strip()
    if text and '.' in text:
        text = text.split('.')[-1]
    return text


def _tool_type(op):
    tool = _get_operation_tool(op)
    if tool is None:
        return 'Unknown'

    for attr in ('type', 'toolType'):
        try:
            if not hasattr(tool, attr):
                continue
            value = getattr(tool, attr)
            if callable(value):
                value = value()
            if value is not None:
                text = str(value)
                if text and '.' in text:
                    text = text.split('.')[-1]
                if text and text.lower() != 'none':
                    return text
        except Exception:
            pass

    for attr in ('description', 'name'):
        try:
            text = _tool_type_from_description(getattr(tool, attr, ''))
            if text:
                return text
        except Exception:
            pass

    return 'Unknown'


def _tool_label(op):
    return 'T{} - {}'.format(_tool_number(op), _tool_type(op))


def _operation_type(op):
    candidates = []
    for attr in ('strategy', 'operationType', 'strategyType'):
        try:
            value = getattr(op, attr)
            if value is not None:
                candidates.append(value)
        except Exception:
            pass

    for value in candidates:
        text = str(value)
        if '.' in text:
            text = text.split('.')[-1]
        if text:
            return text.replace('_', ' ').strip().title()

    return op.objectType.split('::')[-1].replace('_', ' ').strip().title()


def _feed_preview_text(feed_params):
    if not feed_params:
        return 'No supported feed changes'
    return ', '.join(fp['label'] for fp in feed_params)


def _feed_tooltip_text(item):
    feed_params = item['feed_params']
    if not feed_params:
        return 'Correction Factor: {}\nNo supported feed changes'.format(
            _format_correction(item['correction'])
        )

    lines = ['Correction Factor: {}'.format(_format_correction(item['correction']))]
    for fp in feed_params:
        lines.append('{}: {} > {}'.format(
            fp['label'],
            fp['expression_ui'],
            fp['new_expression_ui']
        ))
    return '\n'.join(lines)


def _collect_violations(cam):
    violations = []

    for setup, op in _all_operations(cam):
        try:
            params = op.parameters
            spindle_param = params.itemByName('tool_spindleSpeed')
            if spindle_param is None:
                continue

            try:
                rpm = float(spindle_param.expression)
            except (ValueError, TypeError):
                continue

            if rpm <= MAX_RPM:
                continue

            correction = MAX_RPM / rpm
            feed_params = []

            for i in range(params.count):
                param = params.item(i)
                if not _is_feed_param(param):
                    continue

                expr = param.expression
                new_expr = _scale_expression(expr, correction)
                if new_expr is None:
                    continue

                feed_params.append({
                    'param': param,
                    'name': param.name,
                    'label': _feed_label(param.name),
                    'expression': expr,
                    'expression_ui': _format_expression_for_ui(expr),
                    'new_expression': new_expr,
                    'new_expression_ui': _format_expression_for_ui(new_expr),
                })

            item = {
                'name': op.name,
                'name_short': _truncate_name(op.name),
                'setup_name': getattr(setup, 'name', 'Unknown Setup'),
                'op_type': _operation_type(op),
                'tool_label': _tool_label(op),
                'current_rpm': rpm,
                'correction': correction,
                'spindle_param': spindle_param,
                'feed_params': feed_params,
                'feed_preview': _feed_preview_text(feed_params),
            }
            item['feed_tooltip'] = _feed_tooltip_text(item)
            violations.append(item)
        except Exception:
            continue

    return violations


def _summary_text(violations):
    tools = sorted({item['tool_label'] for item in violations})
    setups = sorted({item['setup_name'] for item in violations})
    lines = [
        'Setups: {}'.format(len(setups)),
        'Operations: {}'.format(len(violations)),
        'Tools: {}'.format(len(tools)),
        'Target RPM: {}'.format(int(MAX_RPM)),
    ]
    return '\n'.join(lines)


def _info_text():
    return (
        'Only operations above {} RPM are listed.\n'
        'Only plain numeric feed expressions are changed. Preview values are rounded to 2 decimals.\n'
        'Toolpaths will regenerate after apply. Use Export JSON to save old/new values in the addon folder.'
    ).format(int(MAX_RPM))


def _export_json_path():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, 'max_spindle_speed_adjustment_export.json')


def _json_ready_value(value):
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return str(value)


def _violations_to_export_payload(violations):
    operations = []
    for item in violations:
        feed_changes = []
        for fp in item['feed_params']:
            feed_changes.append({
                'paramName': fp['name'],
                'label': fp['label'],
                'oldExpression': fp['expression'],
                'oldExpressionUi': fp['expression_ui'],
                'newExpression': fp['new_expression'],
                'newExpressionUi': fp['new_expression_ui'],
            })

        operations.append({
            'setupName': item['setup_name'],
            'operationName': item['name'],
            'operationType': item['op_type'],
            'tool': item['tool_label'],
            'currentRpm': _json_ready_value(item['current_rpm']),
            'currentRpmUi': _format_rpm(item['current_rpm']),
            'targetRpm': _json_ready_value(MAX_RPM),
            'targetRpmUi': _format_rpm(MAX_RPM),
            'correctionFactor': _json_ready_value(item['correction']),
            'correctionFactorUi': _format_correction(item['correction']),
            'spindleChange': {
                'oldExpression': str(item['spindle_param'].expression),
                'oldExpressionUi': _format_expression_for_ui(item['spindle_param'].expression),
                'newExpression': str(int(MAX_RPM)),
                'newExpressionUi': _format_rpm(MAX_RPM),
            },
            'feedChanges': feed_changes,
        })

    return {
        'maxRpm': _json_ready_value(MAX_RPM),
        'maxRpmUi': _format_rpm(MAX_RPM),
        'operationCount': len(operations),
        'setupCount': len({item['setup_name'] for item in violations}),
        'exportedFrom': os.path.abspath(__file__),
        'operations': operations,
    }


def _export_violations_to_json(violations):
    path = _export_json_path()
    payload = _violations_to_export_payload(violations)
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    return path


def _add_read_only_cell(table_input, row, column, input_id, text, tooltip='', is_full_width=False):
    cell = table_input.commandInputs.addTextBoxCommandInput(
        input_id,
        '',
        text,
        1,
        True
    )
    if tooltip:
        try:
            cell.tooltip = tooltip
        except Exception:
            pass
        try:
            cell.tooltipDescription = tooltip
        except Exception:
            pass
    table_input.addCommandInput(cell, row, column, is_full_width)


def _populate_table(inputs, violations):
    global _ROW_ACTIONS

    _ROW_ACTIONS = {}
    table_input = inputs.addTableCommandInput(TABLE_INPUT_ID, 'Operations', 6, '2:2:2:1:1:4')
    table_input.tablePresentationStyle = adsk.core.TablePresentationStyles.itemBorderTablePresentationStyle

    try:
        table_input.maximumVisibleRows = TABLE_VISIBLE_ROWS
    except Exception:
        pass

    try:
        table_input.minimumVisibleRows = min(TABLE_VISIBLE_ROWS, max(1, len(violations)))
    except Exception:
        pass

    headers = ['Type', 'Operation', 'Tool', 'RPM', 'Action', 'Feed Changes']
    for column, header in enumerate(headers):
        _add_read_only_cell(table_input, 0, column, 'header_{}'.format(column), '<b>{}</b>'.format(header))

    for row_index, item in enumerate(violations, start=1):
        row_id = 'row_{}'.format(row_index)
        _add_read_only_cell(table_input, row_index, 0, '{}_type'.format(row_id), item['op_type'], item['op_type'])
        _add_read_only_cell(table_input, row_index, 1, '{}_name'.format(row_id), item['name_short'], item['name'])
        _add_read_only_cell(table_input, row_index, 2, '{}_tool'.format(row_id), item['tool_label'], item['tool_label'])
        _add_read_only_cell(table_input, row_index, 3, '{}_rpm'.format(row_id), _format_rpm(item['current_rpm']))

        change_id = '{}_change'.format(row_id)
        change_button = table_input.commandInputs.addBoolValueInput(
            change_id,
            '',
            False,
            '',
            False
        )
        change_button.text = 'Change'
        table_input.addCommandInput(change_button, row_index, 4, False)
        _ROW_ACTIONS[change_id] = item

        feed_cell = table_input.commandInputs.addTextBoxCommandInput(
            '{}_feed'.format(row_id),
            '',
            item['feed_preview'],
            1,
            True
        )
        try:
            feed_cell.tooltip = item['feed_tooltip']
            feed_cell.tooltipDescription = item['feed_tooltip']
        except Exception:
            pass
        table_input.addCommandInput(feed_cell, row_index, 5, False)


def _setup_names(violations):
    return sorted({item['setup_name'] for item in violations})


def _filter_violations_by_setup(violations, setup_name):
    if not setup_name or setup_name == 'All Setups':
        return list(violations)
    return [item for item in violations if item['setup_name'] == setup_name]


def _current_filtered_violations(inputs):
    dropdown = inputs.itemById(SETUP_FILTER_INPUT_ID)
    selected = 'All Setups'
    try:
        if dropdown and dropdown.selectedItem:
            selected = dropdown.selectedItem.name
    except Exception:
        pass
    return _filter_violations_by_setup(_VIOLATIONS_CACHE, selected)


def _refresh_visible_data(cmd_inputs):
    global _VISIBLE_VIOLATIONS_CACHE

    _VISIBLE_VIOLATIONS_CACHE = _current_filtered_violations(cmd_inputs)

    summary_input = cmd_inputs.itemById(SUMMARY_INPUT_ID)
    if summary_input:
        try:
            summary_input.text = _summary_text(_VISIBLE_VIOLATIONS_CACHE)
        except Exception:
            pass

    existing_table = cmd_inputs.itemById(TABLE_INPUT_ID)
    if existing_table:
        try:
            existing_table.deleteMe()
        except Exception:
            pass

    _populate_table(cmd_inputs, _VISIBLE_VIOLATIONS_CACHE)


def _apply_corrections(violations):
    ok_count = 0
    err_lines = []

    for item in violations:
        try:
            item['spindle_param'].expression = str(int(MAX_RPM))
            for fp in item['feed_params']:
                fp['param'].expression = fp['new_expression']
            ok_count += 1
        except Exception:
            err_lines.append(
                'Error in "{}": {}'.format(item['name'], traceback.format_exc())
            )

    return ok_count, err_lines


def _apply_single_correction(item):
    try:
        item['spindle_param'].expression = str(int(MAX_RPM))
        for fp in item['feed_params']:
            fp['param'].expression = fp['new_expression']
        return True, ''
    except Exception:
        return False, traceback.format_exc()


def _single_change_summary(item):
    lines = [
        'Applied changes to "{}".'.format(item['name']),
        '',
        'Spindle Speed: {} -> {}'.format(
            _format_rpm(item['current_rpm']),
            int(MAX_RPM)
        ),
        'Correction Factor: {}'.format(_format_correction(item['correction'])),
    ]

    if item['feed_params']:
        lines.append('Feed Changes:')
        for fp in item['feed_params']:
            lines.append('{}: {} -> {}'.format(
                fp['label'],
                fp['expression_ui'],
                fp['new_expression_ui']
            ))
    else:
        lines.append('Feed Changes: none')

    return '\n'.join(lines)


def _all_changes_summary(violations, ok_count, err_lines):
    lines = ['Applied changes to {} of {} operations.'.format(ok_count, len(violations))]

    for item in violations:
        lines.append('')
        lines.append('{}: Spindle Speed {} -> {}'.format(
            item['name'],
            _format_rpm(item['current_rpm']),
            int(MAX_RPM)
        ))
        lines.append('Correction Factor: {}'.format(_format_correction(item['correction'])))
        if item['feed_params']:
            for fp in item['feed_params']:
                lines.append('{}: {} -> {}'.format(
                    fp['label'],
                    fp['expression_ui'],
                    fp['new_expression_ui']
                ))
        else:
            lines.append('Feed Changes: none')

    if err_lines:
        lines.append('')
        lines.append('Errors:')
        lines.extend(err_lines)

    return '\n'.join(lines)


class InputChangedHandler(adsk.core.InputChangedEventHandler):
    _updating = False

    def notify(self, args):
        if InputChangedHandler._updating:
            return

        try:
            changed_input = args.input
            if not changed_input:
                return

            if changed_input.id == SETUP_FILTER_INPUT_ID:
                InputChangedHandler._updating = True
                _refresh_visible_data(args.inputs)
                return

            if changed_input.id == APPLY_ALL_INPUT_ID:
                InputChangedHandler._updating = True
                ok_count, err_lines = _apply_corrections(_VISIBLE_VIOLATIONS_CACHE)
                _get_ui().messageBox(
                    _all_changes_summary(_VISIBLE_VIOLATIONS_CACHE, ok_count, err_lines),
                    '{} - Done'.format(CMD_NAME)
                )
                return

            if changed_input.id == EXPORT_JSON_INPUT_ID:
                InputChangedHandler._updating = True
                path = _export_violations_to_json(_VISIBLE_VIOLATIONS_CACHE)
                _get_ui().messageBox(
                    'JSON export saved to:\n{}'.format(path),
                    CMD_NAME
                )
                return

            item = _ROW_ACTIONS.get(changed_input.id)
            if item is None:
                return

            InputChangedHandler._updating = True
            ok, err = _apply_single_correction(item)
            if ok:
                _get_ui().messageBox(
                    _single_change_summary(item),
                    CMD_NAME
                )
            else:
                _get_ui().messageBox(
                    'Error in "{}":\n{}'.format(item['name'], err),
                    CMD_NAME
                )
        except Exception:
            _get_ui().messageBox(traceback.format_exc(), 'Input Changed Error')
        finally:
            try:
                if args.input and hasattr(args.input, 'value'):
                    args.input.value = False
            except Exception:
                pass
            InputChangedHandler._updating = False


class ExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            ok_count, err_lines = _apply_corrections(_VISIBLE_VIOLATIONS_CACHE)
            _get_ui().messageBox(
                _all_changes_summary(_VISIBLE_VIOLATIONS_CACHE, ok_count, err_lines),
                '{} - Done'.format(CMD_NAME)
            )
        except Exception:
            _get_ui().messageBox(traceback.format_exc(), 'Execution Error')


class DestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _VIOLATIONS_CACHE, _VISIBLE_VIOLATIONS_CACHE, _ROW_ACTIONS

        try:
            _VIOLATIONS_CACHE = []
            _VISIBLE_VIOLATIONS_CACHE = []
            _ROW_ACTIONS = {}
            adsk.terminate()
        except Exception:
            _get_ui().messageBox(traceback.format_exc(), 'Destroy Error')


class CommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        global _VIOLATIONS_CACHE, _VISIBLE_VIOLATIONS_CACHE

        try:
            app = _get_app()
            ui = app.userInterface
            cam = _get_cam(app)
            if cam is None:
                ui.messageBox(
                    'No CAM product was found in the active document.',
                    CMD_NAME
                )
                adsk.terminate()
                return

            _VIOLATIONS_CACHE = _collect_violations(cam)
            if not _VIOLATIONS_CACHE:
                ui.messageBox(
                    'No operations exceed {} RPM. Nothing to change.'.format(int(MAX_RPM)),
                    CMD_NAME
                )
                adsk.terminate()
                return

            _VISIBLE_VIOLATIONS_CACHE = list(_VIOLATIONS_CACHE)

            cmd = args.command
            cmd.isExecutedWhenPreEmpted = False
            try:
                cmd.isOKButtonVisible = False
            except Exception:
                pass

            on_execute = ExecuteHandler()
            cmd.execute.add(on_execute)
            handlers.append(on_execute)

            on_input_changed = InputChangedHandler()
            cmd.inputChanged.add(on_input_changed)
            handlers.append(on_input_changed)

            on_destroy = DestroyHandler()
            cmd.destroy.add(on_destroy)
            handlers.append(on_destroy)

            inputs = cmd.commandInputs
            summary_input = inputs.addTextBoxCommandInput(
                SUMMARY_INPUT_ID,
                'Summary',
                _summary_text(_VISIBLE_VIOLATIONS_CACHE),
                3,
                True
            )
            summary_input.isFullWidth = True

            setup_filter_input = inputs.addDropDownCommandInput(
                SETUP_FILTER_INPUT_ID,
                'Setup',
                adsk.core.DropDownStyles.TextListDropDownStyle
            )
            setup_filter_input.listItems.add('All Setups', True)
            for setup_name in _setup_names(_VIOLATIONS_CACHE):
                setup_filter_input.listItems.add(setup_name, False)

            apply_all_input = inputs.addBoolValueInput(
                APPLY_ALL_INPUT_ID,
                'Apply All',
                False,
                '',
                False
            )
            try:
                apply_all_input.text = 'Apply All Changes'
                apply_all_input.isFullWidth = False
            except Exception:
                pass

            export_json_input = inputs.addBoolValueInput(
                EXPORT_JSON_INPUT_ID,
                'Export JSON',
                False,
                '',
                False
            )
            try:
                export_json_input.text = 'Export JSON'
                export_json_input.isFullWidth = False
            except Exception:
                pass

            info_input = inputs.addTextBoxCommandInput(
                INFO_INPUT_ID,
                'Info',
                _info_text(),
                3,
                True
            )
            info_input.isFullWidth = True

            _populate_table(inputs, _VISIBLE_VIOLATIONS_CACHE)
        except Exception:
            _get_ui().messageBox(traceback.format_exc(), 'Command Creation Error')
            adsk.terminate()


def run(context):
    try:
        ui = _get_ui()
        cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()

        cmd_def = ui.commandDefinitions.addButtonDefinition(
            CMD_ID,
            CMD_NAME,
            CMD_DESCRIPTION
        )

        on_created = CommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        handlers.append(on_created)

        cmd_def.execute()
        adsk.autoTerminate(False)
    except Exception:
        _get_ui().messageBox(traceback.format_exc(), 'Run Error')


def stop(context):
    try:
        ui = _get_ui()
        cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()
    except Exception:
        _get_ui().messageBox(traceback.format_exc(), 'Stop Error')
