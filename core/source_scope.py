"""What IPR reads at each production source, in a reader's words.

A source page that says only "Collected" leaves a reader who cannot find a
publisher's item unable to tell a missed item from one in a section IPR never
opens. Each entry says which listing is read and what that leaves out.

The wording is kept here, apart from the collectors, so the site build does not
import them. `tests/test_source_scope.py` compares the section names, listing
addresses, dates and counts given here with the ones the collectors declare.
"""
from __future__ import annotations

#: Section names as a reader gets them, keyed by the collector's own path.
CHINA_SECTIONS = {
    "pla_daily": {
        "yw_208727": "Top News (要闻)",
        "jw_208551": "Central Military Commission (军委)",
        "zq_208553": "Theater Commands (战区)",
        "bz_208549": "Combat Readiness (备战)",
        "hj_208557": "Navy (海军)",
        "kj_208559": "Air Force (空军)",
        "hjj_208561": "Rocket Force (火箭军)",
        "wj_208567": "People's Armed Police (武警)",
        "fyr": "Spokesperson (发言人)",
    },
    "china_mil_online": {
        "2025xb/H_251454/L_251456": "Latest News",
        "2025xb/V_251452": "Voice",
        "2025xb/C_251453/TE": "Training & Exercise",
        "2025xb/C_251453/EC": "Exchange & Cooperation",
    },
    "mod_china": {
        "gfbw/xwfyr/yzxwfb": "Regular Press Releases (例行新闻发布)",
        "gfbw/xwfyr/fyrthhdjzw": "Spokesperson Q&A (发言人谈话)",
        "gfbw/wzll/yw_214068": "Armed Forces Top News (要闻)",
        "gfbw/wzll/hj": "Navy (海军)",
        "gfbw/wzll/kj": "Air Force (空军)",
        "gfbw/wzll/lj": "Army (陆军)",
    },
}

_SITES = {"pla_daily": "81.cn", "china_mil_online": "eng.chinamil.com.cn",
          "mod_china": "mod.gov.cn"}


def _sections(slug: str) -> str:
    names = list(CHINA_SECTIONS[slug].values())
    return ("These sections of %s: %s and %s. An item that appears only in another "
            "section is not collected." % (_SITES[slug], ", ".join(names[:-1]), names[-1]))


SOURCE_SCOPE = {
    "tw_mofa_en":
        "Taiwan’s Ministry of Foreign Affairs publishes English press releases and statements. "
        "Each day IPR compares the first page of each index with its RSS feed. Only matching "
        "titles, dates, and official links appear here. Items can fall outside that overlap. "
        "IPR does not collect the linked articles or attachments.",
    "pla_daily": _sections("pla_daily"),
    "china_mil_online": _sections("china_mil_online"),
    "mod_china": _sections("mod_china"),
    "xinhua_mil":
        "The military page, news.cn/milpro/, and the articles filed under that address. "
        "The page also links to articles filed under other Xinhua sections, such as "
        "politics and world. Those are not collected.",
    "global_times_mil":
        "The military page, globaltimes.cn/china/military/. It is read once a day, for "
        "that day and the two days before it. An item posted after the day's reading is "
        "left for the next one.",
    "sg_mindef_releases":
        "Pages under mindef.gov.sg/news-and-events/latest-releases/, found through the "
        "ministry's own sitemap.",
    "kr_policy_mnd_releases":
        "Press releases listed under the Ministry of National Defense on korea.kr, the "
        "government's Policy Briefing site. The ministry's own website is not read.",
    "jp_jcg_press_en":
        "The English press-release index, kaiho.mlit.go.jp/e/topics_archive/, and the "
        "releases filed under that address. The index also lists some entries filed "
        "elsewhere on the site, such as under /info/topics/. Those are not collected, and "
        "neither are releases dated before 1 September 2026.",
    "jp_mod_news_ja":
        "The ministry's news feed. Only its PDF documents can be collected, because the "
        "site puts its web pages behind a challenge that IPR does not try to pass.",
    "ph_afp_articles":
        "The articles the Armed Forces of the Philippines publishes at afp.mil.ph/news/.",
    "ph_nsc_official_statements":
        "The official statements listed at nsc.gov.ph/category/official-statements/.",
    "id_kemhan_news":
        "The ministry's Berita (news) listing, kemhan.go.id/category/berita. Other "
        "sections of the site are not collected.",
    "vn_mps_foreign_affairs_vi":
        "The ministry's foreign affairs feed. Other police news on bocongan.gov.vn is "
        "not collected.",
    "vn_vpcp_official_documents_vi":
        "The newest entries in the document list at vanban.chinhphu.vn. IPR links only to "
        "documents issued by the Government Office itself, not those of the Government or the "
        "Prime Minister, and only when the subject line contains one of IPR's fixed phrases. "
        "The Vietnam desk names the subjects. IPR may also publish a machine explanation of "
        "a Government Office document whose full text contains one.",
    "uscc_press_official_metadata":
        "The press-release listing at uscc.gov/press-releases.",
    "us_uscc_press_en":
        "The text of releases in the listing at uscc.gov/press-releases, except three that "
        "IPR holds back and does not read. IPR shows none of that text. A release it has "
        "explained appears with that machine explanation; the others, those three included, "
        "are published only as links.",
    "us_treasury_press_official_metadata":
        "The press-release listing at home.treasury.gov/news/press-releases.",
}
