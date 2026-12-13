"""驗證 `ops/research/benchmark.py` 的全文判定與網頁正文擷取。

主要內容：
- 快照寫入失敗、身分未確認、授權不符或不支援的 XML 不計入合格全文。
- 擷取網頁正文時略過導覽與腳本，保留程式字元、換行與表格儲存格的分隔。
關係與環境：由 pytest 使用合成頁面、替身下載函式與暫存目錄，無需資料庫或網路。
流程位置：來源頁面與評測紀錄 → 擷取、存檔及判定 → 正文與合格結果。
"""

from pathlib import Path
from benchmark import fetch_record, qualify, sources, main_text


def test_snapshot_write_failure_cannot_count_as_full_text(tmp_path,monkeypatch):
    sample=dict(id='fixture',title='Fixture',markers=['source marker'],license='PSF-2.0',
        license_url='https://docs.python.org/3/license.html',license_verified=True,license_link_marker='/license.html')
    body=('<title>Fixture</title><a href="/license.html">License</a><main>'+('source marker '*20)+'</main>').encode()
    monkeypatch.setattr(sources,'fetch',lambda *a,**kw:(body,'https://docs.python.org/fixture','text/html'))
    original=Path.write_text
    def fail_text(path,*args,**kwargs):
        if path.suffix=='.txt':raise OSError('fixture storage unavailable')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'write_text',fail_text)
    result=fetch_record(sample,'A','https://docs.python.org/fixture',tmp_path)
    qualify([result])
    assert result['outcome']=='failed'
    assert result['failure_reason']=='fixture storage unavailable'
    assert not result['qualified_full_text']


def test_missing_html_title_is_unverified_not_a_claimed_doi_mismatch():
    result=dict(id='xml',method='C',title='',outcome='retrieved',identity_match=None,
        license='unknown',extraction_quality='markers-present',failure_reason=None)
    qualify([result])
    assert result['identity_match'] is None
    assert result['failure_reason']=='LICENSE_OR_FULL_TEXT_UNCONFIRMED'
    assert not result['qualified_full_text']


def test_raw_xml_and_unsupported_license_do_not_inflate_coverage():
    base=dict(method='A',outcome='retrieved',title='Fixture',identity_match=True,license='cc-by',extraction_quality='xml-not-supported-in-production')
    rows=[base.copy(),dict(base,method='B',extraction_quality='xml-body-poc'),
        dict(base,method='B',extraction_quality='xml-body-poc',license='unsupported:cc-by-nc-sa'),
        dict(base,method='B',extraction_quality='xml-body-poc',identity_match=False)]
    qualify(rows)
    assert [r['qualified_full_text'] for r in rows]==[False,True,False,False]


def test_extract_official_main_ignores_navigation_script_and_keeps_literals():
    text='Important condition: x != 0. '+('Network data ' * 15)
    result=main_text('<nav>ignore</nav><main><p>'+text+'</p><script>secret</script><pre>a &lt; b</pre></main>')
    assert text in result
    assert 'secret' not in result


def test_official_self_closing_break_and_table_cells_keep_text_boundaries():
    prefix='A documented prerequisite must remain intact. '*3
    value=main_text('<main><p>'+prefix+'before<br/>after</p><table><tr><td>TCP</td><td>reliable</td></tr></table><p>Final required condition.</p></main>')
    assert 'before\nafter' in value
    assert '\tTCP\treliable' in value
    assert 'Final required condition.' in value
