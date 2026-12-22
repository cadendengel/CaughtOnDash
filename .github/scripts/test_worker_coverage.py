"""Tests for worker_coverage.py: python .github/scripts/test_worker_coverage.py"""
import contextlib
import io
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import worker_coverage


def lines(*hits, start=1):
    return ''.join(f'<line number="{start + i}" hits="{hit}"/>' for i, hit in enumerate(hits))


def cls(name, method, complexity, hits, filename='Services\\Client.cs', start=1):
    body = lines(*hits, start=start)
    return (f'<class name="{name}" filename="{filename}"><methods>'
            f'<method name="{method}" complexity="{complexity}"><lines>{body}</lines></method>'
            f'</methods><lines>{body}</lines></class>')


def cobertura(*classes, covered=1, valid=4):
    return (f'<coverage lines-covered="{covered}" lines-valid="{valid}" '
            f'branches-covered="1" branches-valid="3"><packages><package><classes>'
            f'{"".join(classes)}</classes></package></packages></coverage>')


def report_for(*classes, **totals):
    return worker_coverage.build_report(ET.fromstring(cobertura(*classes, **totals)))


def riskiest(report):
    table = report.split('### Riskiest untested parts')[1]
    return [row.split(' | ')[1] for row in table.splitlines() if row.startswith('| Services')]


class ReportTests(unittest.TestCase):
    def test_totals_come_from_the_root_element(self):
        report = report_for(cls('N.Client', 'Run', 2, [0]), covered=576, valid=2216)
        self.assertIn('Lines: 576 of 2216 covered (26.0%)', report)
        self.assertIn('Branches: 33.3%', report)
        self.assertIn(worker_coverage.NOT_MEASURED, report)

    def test_a_line_listed_by_two_classes_is_counted_once(self):
        report = report_for(
            cls('N.Client', 'Run', 1, [0, 1, 0]),
            cls('N.Client/&lt;Send&gt;d__1', 'MoveNext', 1, [1, 0, 0]))
        self.assertIn('| Services/Client.cs | 2 | 3 | 66.7% |', report)
        self.assertEqual(report.count('| Services/Client.cs | 2 |'), 1)

    def test_files_with_the_most_uncovered_lines_come_first(self):
        report = report_for(
            cls('N.A', 'Run', 1, [0], filename='A.cs'),
            cls('N.B', 'Run', 1, [0, 0], filename='B.cs'))
        self.assertLess(report.index('| B.cs |'), report.index('| A.cs |'))

    def test_an_async_method_is_shown_by_its_real_name(self):
        report = report_for(
            cls('N.Client/&lt;DownloadVideo&gt;d__10', 'MoveNext', 3, [0]))
        self.assertEqual(riskiest(report), ['Client.DownloadVideo'])
        self.assertNotIn('MoveNext', report)
        self.assertNotIn('d__', report)

    def test_compiler_names_are_translated(self):
        name = worker_coverage.method_name
        self.assertEqual(name('N.Client/<SendRequest>d__8`1', 'MoveNext'), 'Client.SendRequest')
        self.assertEqual(name('N.Client/<>c__DisplayClass2_0/<<Analyze>b__0>d', 'MoveNext'),
                         'Client.Analyze (lambda)')
        self.assertEqual(name('N.Client/<>c', '<Reorder>b__15_0'), 'Client.Reorder (lambda)')
        self.assertEqual(name('N.Client', '<Order>g__Append|0_0'), 'Client.Order.Append')
        self.assertEqual(name('N.Client/Result', '.ctor'), 'Client.Result.(constructor)')
        self.assertEqual(name('N.Client', 'MoveNext'), 'Client.MoveNext')

    def test_methods_are_ranked_by_score(self):
        report = report_for(
            cls('N.Client', 'Simple', 2, [0, 0]),
            cls('N.Client', 'HalfTested', 10, [1, 0], start=3),
            cls('N.Client', 'Untested', 5, [0, 0], start=5))
        # 5^2 + 5 = 30, 10^2 * 0.5^3 + 10 = 22.5, 2^2 + 2 = 6
        self.assertEqual(riskiest(report),
                         ['Client.Untested', 'Client.HalfTested', 'Client.Simple'])
        self.assertIn('| Client.HalfTested | 50.0% | 22.5 |', report)

    def test_fully_covered_methods_are_left_out(self):
        report = report_for(cls('N.Client', 'Tested', 20, [1, 3]))
        self.assertEqual(riskiest(report), [])

    def test_only_the_ten_riskiest_are_listed(self):
        report = report_for(*[cls('N.Client', f'M{i}', i, [0], start=i) for i in range(1, 13)])
        self.assertEqual(riskiest(report), [f'Client.M{i}' for i in range(12, 2, -1)])


class MainTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.summary = self.folder / 'summary.md'
        self.summary.write_text('earlier step\n', encoding='utf-8')

    def run_main(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(self.summary)}), \
                contextlib.redirect_stdout(out):
            code = worker_coverage.main([str(self.folder)])
        return code, out.getvalue()

    def write_report(self, run, method, mtime):
        path = self.folder / run / 'coverage.cobertura.xml'
        path.parent.mkdir()
        path.write_text(cobertura(cls('N.Client', method, 1, [0])), encoding='utf-8')
        os.utime(path, (mtime, mtime))

    def test_the_newest_report_is_printed_and_appended_to_the_summary(self):
        self.write_report('b-old', 'Old', 1_000_000)
        self.write_report('a-new', 'New', 2_000_000)
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn('Client.New', out)
        self.assertNotIn('Client.Old', out)
        self.assertEqual(self.summary.read_text(encoding='utf-8'), 'earlier step\n' + out)

    def test_a_missing_coverage_file_is_reported_and_fails(self):
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(out, 'No coverage file found\n')
        self.assertEqual(self.summary.read_text(encoding='utf-8'), 'earlier step\n' + out)


if __name__ == '__main__':
    unittest.main()
