"""整期目录的稿件必填项；检查显示、生成和采用共用。

读取实时检查快照而非信任旧目录、目录修正或手改报告。非目录元数据只提醒。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import infocheck, tocmetadata


def required(report: infocheck.InfoReport) -> list[list[str]]:
    """题名署名另由 tocMissing 标识；此处只核对卷期年及起止页。"""
    rows = [[] for _ in report.articles]
    for key, label in (('volume', '卷号'), ('issue', '期号'), ('year', '年份'),
                       ('startPage', '起始页码'), ('endPage', '终止页码')):
        values = [getattr(article, key).strip() for article in report.articles]
        valid = [v.isascii() and v.isdecimal() and len(v) <= 8 and int(v) > 0
                 and (key != 'year' or len(v) == 4) for v in values]
        conflict = (key in ('volume', 'issue', 'year') and
                    len({int(v) for v, ok in zip(values, valid) if ok}) > 1)
        for row, ok in zip(rows, valid):
            if not ok:
                row.append(label)
            elif conflict:
                row.append(label + '不一致')
    for row, article in zip(rows, report.articles):
        if '起始页码' not in row and '终止页码' not in row and int(article.startPage) > int(article.endPage):
            row.append('起止页码倒置')
    return rows


def verify(report_path: Path) -> str:
    """只接受本次源稿能重现的报告，并把所有源稿身份绑定到这次预览。"""
    report = infocheck.process_folders(str(report_path.parent), write=False)
    if not report.articles or report_path.read_text(encoding='utf-8-sig') != report.snapshot:
        raise ValueError('检查报告与当前稿件不符，请重新运行「检查 tex 信息」。')
    problems = []
    digest = hashlib.sha256()
    for i, (data, missing) in enumerate(zip(report.directory, required(report), strict=True), 1):
        missing.extend(tocmetadata.LABELS[k] for k in data['tocMissing'])
        if missing:
            problems.append(f"第 {i} 篇：" + '、'.join(missing))
        digest.update(data['sourceSha256'].encode('ascii'))
    if problems:
        raise ValueError('请在检查结果中核对稿件：' + '；'.join(problems))
    return digest.hexdigest()
