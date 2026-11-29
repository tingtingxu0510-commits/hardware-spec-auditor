"""Streamlit 仅负责交互，通过HTTP调用后端，绝不另建索引。"""
import json
import os
import httpx
import pandas as pd
import streamlit as st

st.set_page_config(page_title='硬件规格预审', page_icon='🔎', layout='wide')
API = os.getenv('SPEC_API_URL', 'http://127.0.0.1:8000')


def request(method, path, **kwargs):
    try:
        response = httpx.request(method, API + path, timeout=120, **kwargs)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        message = str(exc)
        if isinstance(exc, httpx.HTTPStatusError):
            message = exc.response.text
        st.error('后端请求失败：' + message)
        return None

st.title('产品规格单智能校验平台')
st.caption('批量抽取 · 跨版本校验 · 证据审计 | 预审辅助工具，需工程师终审')
tabs = st.tabs(['① 文档与版本', '② 批量预审', '③ 版本比对', '④ 审计大盘', '⑤ 坏 case', '⑥ 参数查阅（附属）'])
health = request('GET', '/health')
if health:
    st.sidebar.write('实际配置', health)
    if health['retrieval_mode'] == 'offline':
        st.sidebar.warning('离线验证模式：哈希向量 + 词面重排，不代表神经检索精度。')
docs = request('GET', '/documents') or []
with tabs[0]:
    with st.form('upload'):
        product = st.text_input('产品编号', 'HX-100')
        version = st.text_input('版本号', '1.0')
        doc_type = st.selectbox('文档类型', ['spec','test','revision'])
        files = st.file_uploader('同一产品版本可多文件导入；不同版本分次上传', type=['txt','md','pdf','docx'], accept_multiple_files=True)
        if st.form_submit_button('导入文档'):
            success = 0
            for f in files:
                if request('POST', '/documents', data=dict(product=product, version=version, doc_type=doc_type), files={'file': (f.name, f.getvalue())}):
                    success += 1
            st.success(f'成功导入 {success}/{len(files)} 份；请刷新文档列表')
    st.dataframe(docs, use_container_width=True)
    if docs:
        chosen = st.selectbox('选择文档维护', docs, format_func=lambda d: f"{d['product']} / {d['version']} / {d['name']} ({'有效' if d['active'] else '作废'})")
        if st.button('切换有效 / 作废状态'):
            if request('PATCH', '/documents/' + chosen['id'], json={'active': not bool(chosen['active'])}):
                st.rerun()
    if st.button('刷新文档列表'):
        st.rerun()
versions = sorted({(d['product'], d['version']) for d in docs if d['active']})
with tabs[1]:
    selected = st.multiselect('选择待处理产品与版本', versions, default=versions)
    if st.button('提交后台批量预审', disabled=not selected):
        result = request('POST', '/jobs', json={'versions': [dict(product=p, version=v) for p,v in selected]})
        if result:
            st.session_state['job_id'] = result['id']
            st.success('任务已提交：' + result['id'])
    if st.button('刷新任务状态'):
        st.rerun()
    jobs = request('GET', '/jobs') or []
    st.dataframe([{k:v for k,v in j.items() if k not in ('errors','run_ids','comparison_ids')} for j in jobs], use_container_width=True)
    if jobs:
        job_id = st.selectbox('查看批次报告', [j['id'] for j in jobs][::-1])
        report = request('GET', '/jobs/' + job_id + '/report')
        if report:
            st.json(report['summary'])
            if report['job']['errors']:
                st.error(report['job']['errors'])
            st.download_button('下载完整批次报告 JSON', json.dumps(report, ensure_ascii=False, indent=2), 'batch-report.json', 'application/json')
with tabs[2]:
    products = sorted({p for p,v in versions})
    if products:
        p = st.selectbox('待比对产品', products)
        vs = [v for product,v in versions if product == p]
        a = st.selectbox('旧版本', vs)
        b = st.selectbox('新版本', vs, index=min(1,len(vs)-1))
        if st.button('执行指定版本比对', disabled=a == b):
            report = request('POST', '/comparisons', json=dict(product=p, old_version=a, new_version=b))
            if report:
                st.session_state['comparison'] = report
        report = st.session_state.get('comparison')
        if report:
            st.dataframe([{k:v for k,v in x.items() if k not in ('evidence','change_evidence')} for x in report['items']], use_container_width=True)
            st.download_button('导出版本变更报告', json.dumps(report, ensure_ascii=False, indent=2), 'comparison.json')
            with st.expander('逐项证据与变更依据'):
                st.json(report)
summary = request('GET', '/dashboard')
with tabs[3]:
    if summary:
        cols = st.columns(4)
        for col, label, key in zip(cols, ['文档总量','确定字段数','变更数','冲突告警数'], ['documents_total','extracted_fields','changes','conflict_alerts']):
            col.metric(label, summary[key])
        st.write(f"有效文档 {summary['documents_active']}；过期版本 {summary['stale_versions']}；待复核字段 {summary['review_fields']}")
        if summary['root_causes']:
            st.bar_chart(pd.DataFrame({'根因候选': list(summary['root_causes']), '异常数': list(summary['root_causes'].values())}).set_index('根因候选'))
        st.warning(summary['disclaimer'])
with tabs[4]:
    if summary:
        causes = st.multiselect('筛选根因', list(summary['root_causes']), default=list(summary['root_causes']))
        cases = [c for c in summary['bad_cases'] if c['root_cause_label'] in causes]
        st.download_button('导出坏 case（含全部原文证据）', json.dumps(cases, ensure_ascii=False, indent=2), 'bad-cases.json', 'application/json')
        for i, case in enumerate(cases):
            with st.expander(f"{i+1}. {case['product']} / {case['version']} / {case['field']} · {case['root_cause_label']}"):
                st.write(case['message'])
                st.json(case)
with tabs[5]:
    st.info('仅查阅已经处理的结构化参数和证据，不提供聊天问答。')
    if versions:
        p,v = st.selectbox('产品 / 版本', versions)
        if st.button('查阅参数证据'):
            result = request('GET', f'/parameters/{p}/{v}')
            if result:
                if result['stale']:
                    st.warning('此结果已过期，请重新提交预审。')
                st.json(result['fields'])
