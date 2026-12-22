"""Turn the desktop worker's cobertura coverage file into a Markdown report.

Usage: python worker_coverage.py RESULTS_DIR

Reads the newest coverage.cobertura.xml below RESULTS_DIR, prints the report and,
when GITHUB_STEP_SUMMARY is set, appends it to that file. Exits 1 only when
there is no coverage file: low coverage never fails a run.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

RISKIEST_COUNT = 10

NOT_MEASURED = ('Not measured: the WPF and Avalonia window projects (`worker` and '
                '`CaughtOnDash.Worker.Mac`), because no test project references them.')


def find_report(results_dir):
    reports = Path(results_dir).rglob('coverage.cobertura.xml')
    return max(reports, key=lambda path: path.stat().st_mtime, default=None)


def method_name(class_name, method):
    """The name as written in the source, not as the compiler generated it."""
    outer, *nested = class_name.split('/')
    names = [outer.rsplit('.', 1)[-1]]
    for part in nested:
        # An async or iterator method is a nested class, <Name>d__7, whose
        # MoveNext method holds the body.
        state_machine = re.fullmatch(r'<(.+)>d(__\d+)?(`\d+)?', part)
        if state_machine and method == 'MoveNext':
            method = state_machine.group(1)
        elif not part.startswith('<>'):  # <>c... only holds lambdas
            names.append(part)

    local = re.fullmatch(r'<(.+)>g__(.+)\|.+', method)
    anonymous = re.fullmatch(r'<(.+)>b__.+', method)
    if local:
        method = f'{local.group(1)}.{local.group(2)}'
    elif anonymous:
        method = f'{anonymous.group(1)} (lambda)'
    method = {'.ctor': '(constructor)', '.cctor': '(static constructor)'}.get(method, method)
    return '.'.join(names + [method])


def line_hits(element):
    """{line number: was it run} for every line below a class or a method."""
    hits = {}
    for line in element.iter('line'):
        number = int(line.get('number'))
        hits[number] = hits.get(number, False) or int(line.get('hits')) > 0
    return hits


def percent(covered, total):
    return f'{100 * covered / total:.1f}%' if total else 'n/a'


def build_report(root):
    files = {}
    methods = []
    for cls in root.iter('class'):
        filename = cls.get('filename').replace('\\', '/')
        # Async methods and lambdas are separate classes of the same file, so
        # a line can be listed more than once.
        lines = files.setdefault(filename, {})
        for number, hit in line_hits(cls).items():
            lines[number] = lines.get(number, False) or hit

        for method in cls.iter('method'):
            hits = line_hits(method)
            if not hits or all(hits.values()):
                continue
            covered = sum(hits.values()) / len(hits)
            complexity = float(method.get('complexity'))
            score = complexity ** 2 * (1 - covered) ** 3 + complexity  # CRAP
            name = method_name(cls.get('name'), method.get('name'))
            methods.append((score, filename, name, covered))

    lines_covered = int(root.get('lines-covered'))
    lines_valid = int(root.get('lines-valid'))
    branches = percent(int(root.get('branches-covered')), int(root.get('branches-valid')))

    report = [
        '## Desktop worker test coverage',
        '',
        f'**Lines: {lines_covered} of {lines_valid} covered '
        f'({percent(lines_covered, lines_valid)})**. Branches: {branches}.',
        '',
        NOT_MEASURED,
        '',
        '### Files',
        '',
        '| File | Covered lines | Total lines | Percent |',
        '|---|---:|---:|---:|',
    ]
    by_uncovered = sorted(files.items(),
                          key=lambda item: (sum(item[1].values()) - len(item[1]), item[0]))
    for filename, lines in by_uncovered:
        report.append(f'| {filename} | {sum(lines.values())} | {len(lines)} '
                      f'| {percent(sum(lines.values()), len(lines))} |')

    report += [
        '',
        '### Riskiest untested parts',
        '',
        'Score (CRAP): complexity^2 * (1 - covered)^3 + complexity. Higher is riskier; '
        'fully covered methods are left out.',
        '',
        '| File | Method | Covered | Score |',
        '|---|---|---:|---:|',
    ]
    methods.sort(key=lambda item: (-item[0], item[1], item[2]))
    for score, filename, name, covered in methods[:RISKIEST_COUNT]:
        report.append(f'| {filename} | {name} | {100 * covered:.1f}% | {score:.1f} |')

    return '\n'.join(report) + '\n'


def main(argv):
    if len(argv) != 1:
        print('Usage: python worker_coverage.py RESULTS_DIR', file=sys.stderr)
        return 2

    path = find_report(argv[0])
    report = build_report(ET.parse(path).getroot()) if path else 'No coverage file found\n'

    print(report, end='')
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as handle:
            handle.write(report)
    return 0 if path else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
