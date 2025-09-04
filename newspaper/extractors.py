# -*- coding: utf-8 -*-
"""
Newspaper uses much of python-goose's extraction code. View their license:
https://github.com/codelucas/newspaper/blob/master/GOOSE-LICENSE.txt

Keep all html page extraction code within this file. Abstract any
lxml or soup parsing code in the parsers.py file!
"""
__title__ = 'newspaper'
__author__ = 'Lucas Ou-Yang'
__license__ = 'MIT'
__copyright__ = 'Copyright 2014, Lucas Ou-Yang'

import copy
import logging
import re
from typing import Optional
from collections import defaultdict

from dateutil.parser import parse as date_parser
from tldextract import tldextract
from urllib.parse import urljoin, urlparse, urlunparse

from . import urls
from .utils import StringReplacement, StringSplitter

log = logging.getLogger(__name__)

MOTLEY_REPLACEMENT = StringReplacement("&#65533;", "")
ESCAPED_FRAGMENT_REPLACEMENT = StringReplacement(
    "#!", "?_escaped_fragment_=")
TITLE_REPLACEMENTS = StringReplacement("&raquo;", "»")
PIPE_SPLITTER = StringSplitter("\\|")
DASH_SPLITTER = StringSplitter(" - ")
UNDERSCORE_SPLITTER = StringSplitter("_")
SLASH_SPLITTER = StringSplitter("/")
ARROWS_SPLITTER = StringSplitter(" » ")
COLON_SPLITTER = StringSplitter(":")
SPACE_SPLITTER = StringSplitter(' ')
NO_STRINGS = set()
A_REL_TAG_SELECTOR = "a[rel=tag]"
A_HREF_TAG_SELECTOR = ("a[href*='/tag/'], a[href*='/tags/'], "
                       "a[href*='/topic/'], a[href*='?keyword=']")
RE_LANG = r'^[A-Za-z]{2}$'

good_paths = ['story', 'article', 'feature', 'featured', 'slides',
              'slideshow', 'gallery', 'news', 'video', 'media',
              'v', 'radio', 'press']
bad_chunks = ['careers', 'contact', 'about', 'faq', 'terms', 'privacy',
              'advert', 'preferences', 'feedback', 'info', 'browse', 'howto',
              'account', 'subscribe', 'donate', 'shop', 'admin']
bad_domains = ['amazon', 'doubleclick', 'twitter']


class ContentExtractor(object):
    def __init__(self, config):
        self.config = config
        self.parser = self.config.get_parser()
        self.language = config.language
        self.stopwords_class = config.stopwords_class
        self.FILTER_REGEX = re.compile(r'[^\u4e00-\u9fa5a-zA-Z0-9\ ]')
        self.DELIMITERS = [
            ('|', PIPE_SPLITTER),
            ('-', DASH_SPLITTER),
            ('_', UNDERSCORE_SPLITTER),
            ('/', SLASH_SPLITTER),
            (' » ', ARROWS_SPLITTER)
        ]
        self.MIN_H1_LENGTH = 5

    def update_language(self, meta_lang):
        """Required to be called before the extraction process in some
        cases because the stopwords_class has to set incase the lang
        is not latin based
        """
        if meta_lang:
            self.language = meta_lang
            self.stopwords_class = \
                self.config.get_stopwords_class(meta_lang)

    def get_authors(self, doc):
        """Fetch the authors of the article, return as a list
        Only works for english articles
        """
        _digits = re.compile('\d')

        def contains_digits(d):
            return bool(_digits.search(d))

        def uniqify_list(lst):
            """Remove duplicates from provided list but maintain original order.
              Derived from http://www.peterbe.com/plog/uniqifiers-benchmark
            """
            seen = {}
            result = []
            for item in lst:
                if item.lower() in seen:
                    continue
                seen[item.lower()] = 1
                result.append(item.title())
            return result

        def parse_byline(search_str):
            """
            Takes a candidate line of html or text and
            extracts out the name(s) in list form:
            >>> parse_byline('<div>By: <strong>Lucas Ou-Yang</strong>,<strong>Alex Smith</strong></div>')
            ['Lucas Ou-Yang', 'Alex Smith']
            """
            # Remove HTML boilerplate
            search_str = re.sub('<[^<]+?>', '', search_str)

            # Remove original By statement
            search_str = re.sub('[bB][yY][\:\s]|[fF]rom[\:\s]', '', search_str)

            search_str = search_str.strip()

            # Chunk the line by non alphanumeric tokens (few name exceptions)
            # >>> re.split("[^\w\'\-\.]", "Tyler G. Jones, Lucas Ou, Dean O'Brian and Ronald")
            # ['Tyler', 'G.', 'Jones', '', 'Lucas', 'Ou', '', 'Dean', "O'Brian", 'and', 'Ronald']
            name_tokens = re.split("[^\w\'\-\.]", search_str)
            name_tokens = [s.strip() for s in name_tokens]

            _authors = []
            # List of first, last name tokens
            curname = []
            delimiters = ['and', ',', '']

            for token in name_tokens:
                if token in delimiters:
                    if len(curname) > 0:
                        _authors.append(' '.join(curname))
                        curname = []

                elif not contains_digits(token):
                    curname.append(token)

            # One last check at end
            valid_name = (len(curname) >= 2)
            if valid_name:
                _authors.append(' '.join(curname))

            return _authors

        # Try 1: Search popular author tags for authors

        ATTRS = ['name', 'rel', 'itemprop', 'class', 'id']
        VALS = ['author', 'byline', 'dc.creator', 'byl']
        matches = []
        authors = []

        for attr in ATTRS:
            for val in VALS:
                # found = doc.xpath('//*[@%s="%s"]' % (attr, val))
                found = self.parser.getElementsByTag(doc, attr=attr, value=val)
                matches.extend(found)

        for match in matches:
            content = ''
            if match.tag == 'meta':
                mm = match.xpath('@content')
                if len(mm) > 0:
                    content = mm[0]
            else:
                content = match.text or ''
            if len(content) > 0:
                authors.extend(parse_byline(content))

        return uniqify_list(authors)

        # TODO Method 2: Search raw html for a by-line
        # match = re.search('By[\: ].*\\n|From[\: ].*\\n', html)
        # try:
        #    # Don't let zone be too long
        #    line = match.group(0)[:100]
        #    authors = parse_byline(line)
        # except:
        #    return [] # Failed to find anything
        # return authors





    def get_title(self, doc) -> str:
        """从HTML文档中提取并优化文章标题（类中的方法，依赖self.parser）"""
        final_title = ""

        # 步骤1：提取基础title（<title>标签）
        title_elements = self.parser.getElementsByTag(doc, tag='title')
        if not (title_elements and len(title_elements) > 0):
            return final_title  # 无title标签，返回空

        # 安全获取<title>文本
        title_text = self._safe_get_text(title_elements[0])
        used_delimiter = False

        # 步骤2：提取辅助标题（h1 + og:title）
        h1_text = self._extract_valid_h1(doc)
        og_title = self._extract_og_title(doc)

        # 步骤3：标准化所有标题
        norm_title = self._normalize_text(title_text)
        norm_h1 = self._normalize_text(h1_text)
        norm_og = self._normalize_text(og_title)

        # 步骤4：按规则选择最优标题
        if h1_text == title_text:
            used_delimiter = True
        elif h1_text and og_title and norm_h1 == norm_og:
            title_text = h1_text
            used_delimiter = True
        elif h1_text and og_title and (norm_h1 in norm_title) and (norm_og in norm_title) and (
                len(h1_text) > len(og_title)):
            title_text = h1_text
            used_delimiter = True
        elif og_title and (norm_og != norm_title) and norm_title.startswith(norm_og):
            title_text = og_title
            used_delimiter = True
        elif h1_text and not og_title:
            title_text = h1_text
            used_delimiter = True

        # 步骤5：分割<title>（未触发上述规则时）
        if not used_delimiter and isinstance(title_text, str):
            for delimiter, splitter in self.DELIMITERS:
                if delimiter in title_text:
                    title_text = self.split_title(title_text, splitter, h1_text)
                    used_delimiter = True
                    break

        # 步骤6：最终优化
        final_title = MOTLEY_REPLACEMENT.replaceAll(title_text) if (
                    MOTLEY_REPLACEMENT and isinstance(title_text, str)) else title_text
        norm_final = self._normalize_text(final_title)
        if h1_text and (norm_final in norm_h1 or len(norm_final) < len(norm_h1) / 2):
            final_title = h1_text

        return final_title.strip()

    def split_title(self, title: str, splitter, hint: Optional[str] = None) -> str:
        """分割标题并选择最优片段"""
        title_pieces = splitter.split(title) if (splitter and isinstance(title, str)) else [title]
        if not title_pieces:
            return title.strip() if isinstance(title, str) else ""

        norm_hint = self._normalize_text(hint) if hint else None
        best_index = 0
        max_length = 0

        for idx, piece in enumerate(title_pieces):
            piece_stripped = piece.strip()
            norm_piece = self._normalize_text(piece_stripped)
            current_length = len(norm_piece)

            if norm_hint and norm_hint in norm_piece:
                best_index = idx
                break
            if current_length > max_length:
                max_length = current_length
                best_index = idx

        best_piece = title_pieces[best_index].strip()
        return TITLE_REPLACEMENTS.replaceAll(best_piece) if TITLE_REPLACEMENTS else best_piece

    # 工具方法（需作为类的成员方法）
    def _normalize_text(self, text: Optional[str]) -> str:
        """标准化文本用于对比"""
        if not text:
            return ""
        filtered_text = self.FILTER_REGEX.sub('', text.strip())
        return filtered_text.lower()

    def _safe_get_text(self, element) -> str:
        """通过self.parser安全获取文本"""
        text = self.parser.getText(element)
        return text.strip() if (text and isinstance(text, str)) else ""

    def _extract_valid_h1(self, doc) -> str:
        """提取有效h1标签内容"""
        h1_elements = self.parser.getElementsByTag(doc, tag='h1') or []
        if not h1_elements:
            return ""

        h1_texts = list({self._safe_get_text(elem) for elem in h1_elements})
        h1_texts.sort(key=lambda x: len(x), reverse=True)

        for h1_text in h1_texts:
            if len(h1_text) >= self.MIN_H1_LENGTH:
                return h1_text
        return ""

    def _extract_og_title(self, doc) -> str:
        """提取og:title元标签内容"""
        og_prop = self.get_meta_content(doc, 'meta[property="og:title"]')
        og_name = self.get_meta_content(doc, 'meta[name="og:title"]')

        og_text = self._safe_get_text(og_prop) if og_prop else ""
        if not og_text:
            og_text = self._safe_get_text(og_name) if og_name else ""
        return og_text

    def get_publishing_date(self, url, doc):
        """3 strategies for publishing date extraction. The strategies
        are descending in accuracy and the next strategy is only
        attempted if a preferred one fails.

        1. Pubdate from URL
        2. Pubdate from metadata
        3. Raw regex searches in the HTML + added heuristics
        """

        def parse_date_str(date_str):
            if date_str:
                try:
                    # 清理日期字符串中的空白字符
                    clean_date = ' '.join(date_str.strip().split())
                    return date_parser(clean_date)
                except (ValueError, OverflowError, AttributeError, TypeError):
                    return None

        # 策略1: 从URL提取日期
        date_match = re.search(urls.STRICT_DATE_REGEX, url)
        if date_match:
            date_str = date_match.group(0)
            datetime_obj = parse_date_str(date_str)
            if datetime_obj:
                return datetime_obj

        # 策略2: 从元数据提取日期
        PUBLISH_DATE_TAGS = [
            {'attribute': 'property', 'value': 'rnews:datePublished', 'content': 'content'},
            {'attribute': 'property', 'value': 'article:published_time', 'content': 'content'},
            {'attribute': 'name', 'value': 'OriginalPublicationDate', 'content': 'content'},
            {'attribute': 'itemprop', 'value': 'datePublished', 'content': 'datetime'},
            {'attribute': 'property', 'value': 'og:published_time', 'content': 'content'},
            {'attribute': 'name', 'value': 'article_date_original', 'content': 'content'},
            {'attribute': 'name', 'value': 'publication_date', 'content': 'content'},
            {'attribute': 'name', 'value': 'sailthru.date', 'content': 'content'},
            {'attribute': 'name', 'value': 'PublishDate', 'content': 'content'},
            {'attribute': 'pubdate', 'value': 'pubdate', 'content': 'datetime'},
            {'attribute': 'name', 'value': 'date', 'content': 'content'},
            {'attribute': 'name', 'value': 'publishdate', 'content': 'content'},
            {'attribute': 'name', 'value': 'timestamp', 'content': 'content'},
            {'attribute': 'name', 'value': 'dc.date.issued', 'content': 'content'},
            {'attribute': 'property', 'value': 'twitter:created_at', 'content': 'content'},
            {'attribute': 'name', 'value': 'article:published', 'content': 'content'},
        ]
        for known_meta_tag in PUBLISH_DATE_TAGS:
            meta_tags = self.parser.getElementsByTag(
                doc,
                attr=known_meta_tag['attribute'],
                value=known_meta_tag['value'])
            if meta_tags:
                date_str = self.parser.getAttribute(
                    meta_tags[0],
                    known_meta_tag['content'])
                datetime_obj = parse_date_str(date_str)
                if datetime_obj:
                    return datetime_obj

        # 策略3: 从HTML正文提取
        # 3.1 查找<time>标签（语义化标签，优先级高）
        time_tags = self.parser.getElementsByTag(doc, tag='time')
        for time_tag in time_tags:
            # 优先取datetime属性
            date_str = self.parser.getAttribute(time_tag, 'datetime')
            if not date_str:
                # 没有则取标签文本
                date_str = self.parser.getText(time_tag)
            datetime_obj = parse_date_str(date_str)
            if datetime_obj:
                return datetime_obj

        # 3.2 新增: 从常见包含日期的标签中提取（如td, div, span等）
        # 这些标签可能包含"date", "time", "publish"等关键词在class或id中
        date_containing_tags = ['td', 'div', 'span', 'p', 'li']
        for tag in date_containing_tags:
            elements = self.parser.getElementsByTag(doc, tag=tag)
            for element in elements:
                # 检查元素是否有包含日期相关关键词的class或id
                class_attr = self.parser.getAttribute(element, 'class') or ''
                id_attr = self.parser.getAttribute(element, 'id') or ''
                attr_text = f"{class_attr} {id_attr}".lower()

                date_related = any(keyword in attr_text for keyword in
                                   ['date', 'time', 'publish', 'post', 'issue', 'author', 'info'])

                # 获取元素文本
                text_content = self.parser.getText(element).strip()

                # 如果元素有日期相关属性，或者文本看起来像日期，就尝试解析
                if date_related or (text_content and re.search(r'\d{4}[-/]\d{2}[-/]\d{2}', text_content)):
                    datetime_obj = parse_date_str(text_content)
                    if datetime_obj:
                        return datetime_obj

        # 3.3 从文本中用正则搜索（结合上下文关键词）
        html_text = self.parser.getText(doc).lower()

        # 常见日期格式正则
        text_date_patterns = [
            r'\b\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\b',  # YYYY-MM-DD HH:MM:SS
            r'\b\d{4}-\d{2}-\d{2} \d{2}:\d{2}\b',  # YYYY-MM-DD HH:MM
            r'\b\d{4}-\d{2}-\d{2}\b',  # YYYY-MM-DD
            r'\b\d{2}/\d{2}/\d{4}\b',  # MM/DD/YYYY
            r'\b\d{4}/\d{2}/\d{2}\b',  # YYYY/MM/DD
            r'\b\d{2}-\d{2}-\d{4}\b',  # DD-MM-YYYY
            r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2},? \d{4}\b',  # 英文月份
            r'\b\d{1,2} (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{4}\b'  # 日 月 年
        ]

        # 日期相关关键词（提高准确性）
        date_keywords = ['发布', '发表', '出版', '日期', '时间', 'posted', 'published', 'date']

        # 搜索所有可能的日期格式
        for pattern in text_date_patterns:
            matches = re.findall(pattern, html_text)
            for match in matches:
                # 确保匹配是字符串（处理分组情况）
                date_str = match if isinstance(match, str) else ' '.join(match)
                # 检查附近是否有关键词（前后20个字符内）
                start_idx = html_text.find(date_str)
                if start_idx == -1:
                    continue
                # 提取上下文
                context = html_text[max(0, start_idx - 20): start_idx + len(date_str) + 20]
                if any(keyword in context for keyword in date_keywords):
                    datetime_obj = parse_date_str(date_str)
                    if datetime_obj:
                        return datetime_obj

        return None

    # def get_title(self, doc):
    #     """Fetch the article title and analyze it
    #
    #     Assumptions:
    #     - title tag is the most reliable (inherited from Goose)
    #     - h1, if properly detected, is the best (visible to users)
    #     - og:title and h1 can help improve the title extraction
    #     - python == is too strict, often we need to compare filtered
    #       versions, i.e. lowercase and ignoring special chars
    #
    #     Explicit rules:
    #     1. title == h1, no need to split
    #     2. h1 similar to og:title, use h1
    #     3. title contains h1, title contains og:title, len(h1) > len(og:title), use h1
    #     4. title starts with og:title, use og:title
    #     5. use title, after splitting
    #     """
    #     title = ''
    #     title_element = self.parser.getElementsByTag(doc, tag='title')
    #     # no title found
    #     if title_element is None or len(title_element) == 0:
    #         return title
    #
    #     # title elem found
    #     title_text = self.parser.getText(title_element[0])
    #     used_delimeter = False
    #
    #     # title from h1
    #     # - extract the longest text from all h1 elements
    #     # - too short texts (fewer than 2 words) are discarded
    #     # - clean double spaces
    #     title_text_h1 = ''
    #     title_element_h1_list = self.parser.getElementsByTag(doc,
    #                                                          tag='h1') or []
    #     title_text_h1_list = [self.parser.getText(tag) for tag in
    #                           title_element_h1_list]
    #     if title_text_h1_list:
    #         # sort by len and set the longest
    #         title_text_h1_list.sort(key=len, reverse=True)
    #         title_text_h1 = title_text_h1_list[0]
    #         # discard too short texts
    #         if len(title_text_h1.split(' ')) <= 2:
    #             title_text_h1 = ''
    #         # clean double spaces
    #         title_text_h1 = ' '.join([x for x in title_text_h1.split() if x])
    #
    #     # title from og:title
    #     title_text_fb = (
    #     self.get_meta_content(doc, 'meta[property="og:title"]') or
    #     self.get_meta_content(doc, 'meta[name="og:title"]') or '')
    #
    #     # create filtered versions of title_text, title_text_h1, title_text_fb
    #     # for finer comparison
    #     filter_regex = re.compile(r'[^\u4e00-\u9fa5a-zA-Z0-9\ ]')
    #     filter_title_text = filter_regex.sub('', title_text).lower()
    #     filter_title_text_h1 = filter_regex.sub('', title_text_h1).lower()
    #     filter_title_text_fb = filter_regex.sub('', title_text_fb).lower()
    #
    #     # check for better alternatives for title_text and possibly skip splitting
    #     if title_text_h1 == title_text:
    #         used_delimeter = True
    #     elif filter_title_text_h1 and filter_title_text_h1 == filter_title_text_fb:
    #         title_text = title_text_h1
    #         used_delimeter = True
    #     elif filter_title_text_h1 and filter_title_text_h1 in filter_title_text \
    #             and filter_title_text_fb and filter_title_text_fb in filter_title_text \
    #             and len(title_text_h1) > len(title_text_fb):
    #         title_text = title_text_h1
    #         used_delimeter = True
    #     elif filter_title_text_fb and filter_title_text_fb != filter_title_text \
    #             and filter_title_text.startswith(filter_title_text_fb):
    #         title_text = title_text_fb
    #         used_delimeter = True
    #
    #     # split title with |
    #     if not used_delimeter and '|' in title_text:
    #         title_text = self.split_title(title_text, PIPE_SPLITTER,
    #                                       title_text_h1)
    #         used_delimeter = True
    #
    #     # split title with -
    #     if not used_delimeter and '-' in title_text:
    #         title_text = self.split_title(title_text, DASH_SPLITTER,
    #                                       title_text_h1)
    #         used_delimeter = True
    #
    #     # split title with _
    #     if not used_delimeter and '_' in title_text:
    #         title_text = self.split_title(title_text, UNDERSCORE_SPLITTER,
    #                                       title_text_h1)
    #         used_delimeter = True
    #
    #     # split title with /
    #     if not used_delimeter and '/' in title_text:
    #         title_text = self.split_title(title_text, SLASH_SPLITTER,
    #                                       title_text_h1)
    #         used_delimeter = True
    #
    #     # split title with »
    #     if not used_delimeter and ' » ' in title_text:
    #         title_text = self.split_title(title_text, ARROWS_SPLITTER,
    #                                       title_text_h1)
    #         used_delimeter = True
    #
    #     title = MOTLEY_REPLACEMENT.replaceAll(title_text)
    #
    #     # in some cases the final title is quite similar to title_text_h1
    #     # (either it differs for case, for special chars, or it's truncated)
    #     # in these cases, we prefer the title_text_h1
    #     filter_title = filter_regex.sub('', title).lower()
    #     if filter_title_text_h1 == filter_title:
    #         title = title_text_h1
    #
    #     return title
    #
    # def split_title(self, title, splitter, hint=None):
    #     """Split the title to best part possible
    #     """
    #     large_text_length = 0
    #     large_text_index = 0
    #     title_pieces = splitter.split(title)
    #
    #     if hint:
    #         filter_regex = re.compile(r'[^a-zA-Z0-9\ ]')
    #         hint = filter_regex.sub('', hint).lower()
    #
    #     # find the largest title piece
    #     for i, title_piece in enumerate(title_pieces):
    #         current = title_piece.strip()
    #         if hint and hint in filter_regex.sub('', current).lower():
    #             large_text_index = i
    #             break
    #         if len(current) > large_text_length:
    #             large_text_length = len(current)
    #             large_text_index = i
    #
    #     # replace content
    #     title = title_pieces[large_text_index]
    #     return TITLE_REPLACEMENTS.replaceAll(title).strip()

    def get_feed_urls(self, source_url, categories):
        """Takes a source url and a list of category objects and returns
        a list of feed urls
        """
        total_feed_urls = []
        for category in categories:
            kwargs = {'attr': 'type', 'value': 'application\/rss\+xml'}
            feed_elements = self.parser.getElementsByTag(
                category.doc, **kwargs)
            feed_urls = [e.get('href') for e in feed_elements if e.get('href')]
            total_feed_urls.extend(feed_urls)

        total_feed_urls = total_feed_urls[:50]
        total_feed_urls = [urls.prepare_url(f, source_url)
                           for f in total_feed_urls]
        total_feed_urls = list(set(total_feed_urls))
        return total_feed_urls

    def get_favicon(self, doc):
        """Extract the favicon from a website http://en.wikipedia.org/wiki/Favicon
        <link rel="shortcut icon" type="image/png" href="favicon.png" />
        <link rel="icon" type="image/png" href="favicon.png" />
        """
        kwargs = {'tag': 'link', 'attr': 'rel', 'value': 'icon'}
        meta = self.parser.getElementsByTag(doc, **kwargs)
        if meta:
            favicon = self.parser.getAttribute(meta[0], 'href')
            return favicon
        return ''

    def get_meta_lang(self, doc):
        """Extract content language from meta
        """
        # we have a lang attribute in html
        attr = self.parser.getAttribute(doc, attr='lang')
        if attr is None:
            # look up for a Content-Language in meta
            items = [
                {'tag': 'meta', 'attr': 'http-equiv',
                 'value': 'content-language'},
                {'tag': 'meta', 'attr': 'name', 'value': 'lang'}
            ]
            for item in items:
                meta = self.parser.getElementsByTag(doc, **item)
                if meta:
                    attr = self.parser.getAttribute(
                        meta[0], attr='content')
                    break
        if attr:
            value = attr[:2]
            if re.search(RE_LANG, value):
                return value.lower()

        return None

    def get_meta_content(self, doc, metaname):
        """Extract a given meta content form document.
        Example metaNames:
            "meta[name=description]"
            "meta[name=keywords]"
            "meta[property=og:type]"
        """
        meta = self.parser.css_select(doc, metaname)
        content = None
        if meta is not None and len(meta) > 0:
            content = self.parser.getAttribute(meta[0], 'content')
        if content:
            return content.strip()
        return ''

    def get_meta_img_url(self, article_url, doc):
        """Returns the 'top img' as specified by the website
        """
        top_meta_image, try_one, try_two, try_three, try_four = [None] * 5
        try_one = self.get_meta_content(doc, 'meta[property="og:image"]')
        if not try_one:
            link_img_src_kwargs = \
                {'tag': 'link', 'attr': 'rel', 'value': 'img_src|image_src'}
            elems = self.parser.getElementsByTag(doc, use_regex=True, **link_img_src_kwargs)
            try_two = elems[0].get('href') if elems else None

            if not try_two:
                try_three = self.get_meta_content(doc, 'meta[name="og:image"]')

                if not try_three:
                    link_icon_kwargs = {'tag': 'link', 'attr': 'rel', 'value': 'icon'}
                    elems = self.parser.getElementsByTag(doc, **link_icon_kwargs)
                    try_four = elems[0].get('href') if elems else None

        top_meta_image = try_one or try_two or try_three or try_four

        if top_meta_image:
            return urljoin(article_url, top_meta_image)
        return ''

    def get_meta_type(self, doc):
        """Returns meta type of article, open graph protocol
        """
        return self.get_meta_content(doc, 'meta[property="og:type"]')

    def get_meta_description(self, doc):
        """If the article has meta description set in the source, use that
        """
        return self.get_meta_content(doc, "meta[name=description]")

    def get_meta_keywords(self, doc):
        """If the article has meta keywords set in the source, use that
        """
        return self.get_meta_content(doc, "meta[name=keywords]")

    def get_meta_data(self, doc):
        data = defaultdict(dict)
        properties = self.parser.css_select(doc, 'meta')
        for prop in properties:
            key = prop.attrib.get('property') or prop.attrib.get('name')
            value = prop.attrib.get('content') or prop.attrib.get('value')

            if not key or not value:
                continue

            key, value = key.strip(), value.strip()
            if value.isdigit():
                value = int(value)

            if ':' not in key:
                data[key] = value
                continue

            key = key.split(':')
            key_head = key.pop(0)
            ref = data[key_head]

            if isinstance(ref, str) or isinstance(ref, int):
                data[key_head] = {key_head: ref}
                ref = data[key_head]

            for idx, part in enumerate(key):
                if idx == len(key) - 1:
                    ref[part] = value
                    break
                if not ref.get(part):
                    ref[part] = dict()
                elif isinstance(ref.get(part), str) or isinstance(ref.get(part), int):
                    # Not clear what to do in this scenario,
                    # it's not always a URL, but an ID of some sort
                    ref[part] = {'identifier': ref[part]}
                ref = ref[part]
        return data

    def get_canonical_link(self, article_url, doc):
        """
        Return the article's canonical URL

        Gets the first available value of:
        1. The rel=canonical tag
        2. The og:url tag
        """
        links = self.parser.getElementsByTag(doc, tag='link', attr='rel',
                                             value='canonical')

        canonical = self.parser.getAttribute(links[0], 'href') if links else ''
        og_url = self.get_meta_content(doc, 'meta[property="og:url"]')
        meta_url = canonical or og_url or ''
        if meta_url:
            meta_url = meta_url.strip()
            parsed_meta_url = urlparse(meta_url)
            if not parsed_meta_url.hostname:
                # MIGHT not have a hostname in meta_url
                # parsed_url.path might be 'example.com/article.html' where
                # clearly example.com is the hostname
                parsed_article_url = urlparse(article_url)
                strip_hostname_in_meta_path = re. \
                    match(".*{}(?=/)/(.*)".
                          format(parsed_article_url.hostname),
                          parsed_meta_url.path)
                try:
                    true_path = strip_hostname_in_meta_path.group(1)
                except AttributeError:
                    true_path = parsed_meta_url.path

                # true_path may contain querystrings and fragments
                meta_url = urlunparse((parsed_article_url.scheme,
                                       parsed_article_url.hostname, true_path,
                                       '', '', ''))

        return meta_url

    def get_img_urls(self, article_url, doc):
        """Return all of the images on an html page, lxml root
        """
        img_kwargs = {'tag': 'img'}
        img_tags = self.parser.getElementsByTag(doc, **img_kwargs)
        urls = [img_tag.get('src')
                for img_tag in img_tags if img_tag.get('src')]
        img_links = set([urljoin(article_url, url)
                         for url in urls])
        return img_links

    def get_first_img_url(self, article_url, top_node):
        """Retrieves the first image in the 'top_node'
        The top node is essentially the HTML markdown where the main
        article lies and the first image in that area is probably signifigcant.
        """
        node_images = self.get_img_urls(article_url, top_node)
        node_images = list(node_images)
        if node_images:
            return urljoin(article_url, node_images[0])
        return ''

    def _get_urls(self, doc, source_url, titles):
        """Return a list of urls or a list of (url, title_text) tuples
        if specified.
        新增source_url参数，用于将相对路径转换为绝对路径
        """
        if doc is None:
            return []

        a_kwargs = {'tag': 'a'}
        a_tags = self.parser.getElementsByTag(doc, **a_kwargs)

        # TODO: this should be refactored! We should have a separate
        # method which siphones the titles our of a list of <a> tags.
        valid_hrefs = []
        for a in a_tags:
            href = a.get('href')
            # 过滤空值、锚点、脚本链接
            if not href or href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
                continue
            valid_hrefs.append((href, a.text) if titles else href)

        if titles:
            return [(urls.prepare_url(href, source_url), text) for href, text in valid_hrefs]
        absolute_urls = [href for href in valid_hrefs]
        # print("URL获取到的所有a标签URL: %s", absolute_urls)
        absolute_urls = [urls.prepare_url(href, source_url) for href in valid_hrefs]
        # print("种子URL获取到的所有a标签URL（已转为绝对路径）: %s", absolute_urls)
        return absolute_urls

    def get_urls(self, doc_or_html, source_url, titles=False, regex=False):
        """`doc_or_html`s html page or doc and returns list of urls, the regex
        flag indicates we don't parse via lxml and just search the html.
        新增source_url参数，传递给_get_urls用于路径补全
        """
        if doc_or_html is None:
            log.critical('Must extract urls from either html, text or doc!')
            return []
        # If we are extracting from raw text
        if regex:
            doc_or_html = re.sub('<[^<]+?>', ' ', str(doc_or_html))
            doc_or_html = re.findall(
                'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\(\),]|'
                '(?:%[0-9a-fA-F][0-9a-fA-F]))+', doc_or_html)
            doc_or_html = [i.strip() for i in doc_or_html]
            return doc_or_html or []
        # If the doc_or_html is html, parse it into a root
        if isinstance(doc_or_html, str):
            doc = self.parser.fromstring(doc_or_html)
        else:
            doc = doc_or_html
        # 调用_get_urls时传入source_url
        return self._get_urls(doc, source_url, titles)

    def get_category_urls(self, source_url, doc):
        """Inputs source lxml root and source url, extracts domain and
        finds all of the top level urls, we are assuming that these are
        the category urls.
        cnn.com --> [cnn.com/latest, world.cnn.com, cnn.com/asia]
        """
        # 调用get_urls时传入source_url（确保a标签href已转为绝对路径）
        page_urls = self.get_urls(doc, source_url)
        valid_categories = []
        for p_url in page_urls:
            scheme = urls.get_scheme(p_url, allow_fragments=False)
            domain = urls.get_domain(p_url, allow_fragments=False)
            path = urls.get_path(p_url, allow_fragments=False)

            if not domain and not path:
                if self.config.verbose:
                    print('elim category url %s for no domain and path'
                          % p_url)
                continue
            if path and path.startswith('#'):
                if self.config.verbose:
                    print('elim category url %s path starts with #' % p_url)
                continue
            if scheme and (scheme != 'http' and scheme != 'https'):
                if self.config.verbose:
                    print(('elim category url %s for bad scheme, '
                           'not http nor https' % p_url))
                continue

            if domain:
                child_tld = tldextract.extract(p_url)
                domain_tld = tldextract.extract(source_url)
                child_subdomain_parts = child_tld.subdomain.split('.')
                subdomain_contains = False
                for part in child_subdomain_parts:
                    if part == domain_tld.domain:
                        if self.config.verbose:
                            print(('subdomain contains at %s and %s' %
                                   (str(part), str(domain_tld.domain))))
                        subdomain_contains = True
                        break

                # 移除：主域名不匹配且子域名无关的外部链接的排除逻辑
                # 保留：移动版子域名排除逻辑
                if child_tld.subdomain in ['m', 'i']:
                    if self.config.verbose:
                        print(('elim category url %s for mobile '
                               'subdomain' % p_url))
                    continue
                else:
                    valid_categories.append(p_url)
            else:
                # 移除：相对路径的过滤逻辑，保留所有相对路径
                # 不再检查路径片段数量和长度
                path_chunks = [x for x in path.split('/') if len(x) > 0]
                if 'index.html' in path_chunks:
                    path_chunks.remove('index.html')

                # 直接添加所有路径，不做过滤
                valid_categories.append(p_url)
        stopwords = [
            'about', 'help', 'privacy', 'legal', 'feedback', 'sitemap',
            'profile', 'account', 'mobile', 'sitemap', 'facebook', 'myspace',
            'twitter', 'linkedin', 'bebo', 'friendster', 'stumbleupon',
            'youtube', 'vimeo', 'store', 'mail', 'preferences', 'maps',
            'password', 'imgur', 'flickr', 'search', 'subscription', 'itunes',
            'siteindex', 'events', 'stop', 'jobs', 'careers', 'newsletter',
            'subscribe', 'academy', 'shopping', 'purchase', 'site-map',
            'shop', 'donate', 'newsletter', 'product', 'advert', 'info',
            'tickets', 'coupons', 'forum', 'board', 'archive', 'browse',
            'howto', 'how to', 'faq', 'terms', 'charts', 'services',
            'contact', 'plus', 'admin', 'login', 'signup', 'register',
            'developer', 'proxy']

        _valid_categories = []

        for p_url in valid_categories:
            path = urls.get_path(p_url)
            subdomain = tldextract.extract(p_url).subdomain
            conjunction = path + ' ' + subdomain
            bad = False
            for badword in stopwords:
                if badword.lower() in conjunction.lower():
                    if self.config.verbose:
                        print(('elim category url %s for subdomain '
                               'contain stopword!' % p_url))
                    bad = True
                    break
            if not bad:
                _valid_categories.append(p_url)

        _valid_categories.append('/')  # add the root

        for i, p_url in enumerate(_valid_categories):
            if p_url.startswith('://'):
                p_url = 'http' + p_url
                _valid_categories[i] = p_url

            elif p_url.startswith('//'):
                p_url = 'http:' + p_url
                _valid_categories[i] = p_url

            if p_url.endswith('/'):
                p_url = p_url[:-1]
                _valid_categories[i] = p_url

        _valid_categories = list(set(_valid_categories))

        # 对分类URL再次用urljoin补全绝对路径，确保无残留相对路径
        category_urls = [urljoin(source_url, c)
                         for c in _valid_categories if c is not None]
        category_urls = list(set(category_urls))
        print("获取到的分类页面URL（已转为绝对路径）: %s" % category_urls)
        print("获取到的分类页面URL数量为：",len(category_urls))
        return category_urls

    def extract_tags(self, doc):
        if len(list(doc)) == 0:
            return NO_STRINGS
        elements = self.parser.css_select(
            doc, A_REL_TAG_SELECTOR)
        if not elements:
            elements = self.parser.css_select(
                doc, A_HREF_TAG_SELECTOR)
            if not elements:
                return NO_STRINGS

        tags = []
        for el in elements:
            tag = self.parser.getText(el)
            if tag:
                tags.append(tag)
        return set(tags)

    def calculate_best_node(self, doc):
        top_node = None
        nodes_to_check = self.nodes_to_check(doc)
        candidate_nodes = []  # 存储候选节点及其分数
        min_text_length = 25  # 最小文本长度阈值

        for node in nodes_to_check:
            # 1. 获取节点基本信息
            text = self.parser.getText(node).strip()
            text_length = len(text)
            if text_length < min_text_length:
                continue  # 过滤过短文本

            # 2. 计算链接占比（替代getLinkText的实现）
            link_text = ""
            try:
                # 获取所有链接子节点的文本
                link_nodes = self.parser.getChildNodesByTag(node, 'a')
                for link in link_nodes:
                    link_text += self.parser.getText(link).strip() + " "
            except AttributeError:
                # 备选方案：使用链接数量估算
                link_count = self.parser.getLinkCount(node) if hasattr(self.parser, 'getLinkCount') else 0
                link_length = link_count * 10  # 假设每个链接平均10个字符
            else:
                link_length = len(link_text.strip())

            # 计算链接占比
            link_ratio = link_length / text_length if text_length > 0 else 1.0

            # 3. 计算节点深度
            try:
                node_depth = self.parser.getNodeDepth(node)
            except AttributeError:
                node_depth = 5  # 默认中间深度

            # 深度惩罚
            depth_score = 1.0
            if node_depth < 2:
                depth_score = 0.5
            elif node_depth > 10:
                depth_score = 0.3 + (10 - node_depth) * 0.02

            # 4. 子节点质量
            try:
                p_tag_count = self.parser.getTagCount(node, 'p')
            except AttributeError:
                p_tag_count = 0

            valuable_tags = ['div', 'article', 'section', 'main']
            valuable_tag_count = 0
            for tag in valuable_tags:
                try:
                    valuable_tag_count += self.parser.getTagCount(node, tag)
                except AttributeError:
                    continue

            child_node_score = (p_tag_count * 1.5) + valuable_tag_count

            # 5. 文本密度得分
            try:
                node_length = self.parser.getNodeLength(node)
            except AttributeError:
                node_length = text_length * 2  # 近似值

            text_density = text_length / node_length if node_length > 0 else 0.0

            # 6. 计算综合得分
            base_score = text_length * 0.01
            link_penalty = 1.0 - min(link_ratio * 2, 0.8)
            total_score = (
                    base_score * link_penalty * depth_score +
                    child_node_score * 0.5 +
                    text_density * 10
            )

            # 7. 记录节点及其分数 - 修复警告的关键部分
            try:
                parent_node = self.parser.getParent(node)
                # 明确检查是否为None，而不是使用or操作符
                if parent_node is None:
                    parent_node = node
            except AttributeError:
                parent_node = node  # 如果没有getParent方法，使用当前节点

            candidate_nodes.append((parent_node, total_score))

        if not candidate_nodes:
            return top_node

        # 8. 聚合父节点分数
        node_score_map = {}
        for node, score in candidate_nodes:
            if node in node_score_map:
                node_score_map[node] += score
            else:
                node_score_map[node] = score

        # 9. 选择分数最高的节点
        if node_score_map:
            top_node = max(node_score_map.items(), key=lambda x: x[1])[0]

        return top_node

    # def calculate_best_node(self, doc):
    #     top_node = None
    #     nodes_to_check = self.nodes_to_check(doc)
    #     starting_boost = float(1.0)
    #     cnt = 0
    #     i = 0
    #     parent_nodes = []
    #     nodes_with_text = []
    #
    #     for node in nodes_to_check:
    #         text_node = self.parser.getText(node).strip()  # 去除首尾空格
    #         if not text_node:
    #             continue  # 空文本直接排除
    #         # 维度1：字符数（适用于中文等表意文字）
    #         char_count = len(text_node)
    #         # 维度2：词数（适用于英文等空格分隔语言，需简单分词）
    #         word_count = len(text_node.split())  # 基础分词，可替换为更精准的分词工具
    #         # 综合判断：字符数≥20 或 词数≥5（可根据实际场景调整）
    #         is_long_enough = (char_count >= 10) or (word_count >= 10)
    #         high_link_density = self.is_highlink_density(node)
    #         if is_long_enough and not high_link_density:
    #             nodes_with_text.append(node)
    #
    #     nodes_number = len(nodes_with_text)
    #     negative_scoring = 0
    #     bottom_negativescore_nodes = float(nodes_number) * 0.10
    #
    #     for node in nodes_with_text:
    #         boost_score = float(0)
    #         # boost
    #         if self.is_boostable(node):
    #             if cnt >= 0:
    #                 boost_score = float((1.0 / starting_boost) * 50)
    #                 starting_boost += 1
    #         # nodes_number
    #         if nodes_number > 100:
    #             if (nodes_number - i) <= bottom_negativescore_nodes:
    #                 booster = float(
    #                     bottom_negativescore_nodes - (nodes_number - i))
    #                 boost_score = -booster * 2
    #                 negscore = abs(boost_score) + negative_scoring
    #                 if negscore > 50:
    #                     boost_score = float(5)
    #
    #         text_node = self.parser.getText(node)
    #         word_stats = self.stopwords_class(language=self.language). \
    #             get_stopword_count(text_node)
    #         upscore = int(word_stats.get_stopword_count() + boost_score)
    #
    #         parent_node = self.parser.getParent(node)
    #         self.update_score(parent_node, upscore)
    #         self.update_node_count(parent_node, 1)
    #
    #         if parent_node not in parent_nodes:
    #             parent_nodes.append(parent_node)
    #
    #         # Parent of parent node
    #         parent_parent_node = self.parser.getParent(parent_node)
    #         if parent_parent_node is not None:
    #             self.update_node_count(parent_parent_node, 1)
    #             self.update_score(parent_parent_node, upscore / 2)
    #             if parent_parent_node not in parent_nodes:
    #                 parent_nodes.append(parent_parent_node)
    #         cnt += 1
    #         i += 1
    #
    #     top_node_score = 0
    #     for e in parent_nodes:
    #         score = self.get_score(e)
    #
    #         if score > top_node_score:
    #             top_node = e
    #             top_node_score = score
    #
    #         if top_node is None:
    #             top_node = e
    #     return top_node

    def is_boostable(self, node):
        """A lot of times the first paragraph might be the caption under an image
        so we'll want to make sure if we're going to boost a parent node that
        it should be connected to other paragraphs, at least for the first n
        paragraphs so we'll want to make sure that the next sibling is a
        paragraph and has at least some substantial weight to it.
        """
        para = "p"
        steps_away = 0
        minimum_stopword_count = 5
        max_stepsaway_from_node = 3

        nodes = self.walk_siblings(node)
        for current_node in nodes:
            # <p>
            current_node_tag = self.parser.getTag(current_node)
            if current_node_tag == para:
                if steps_away >= max_stepsaway_from_node:
                    return False
                paragraph_text = self.parser.getText(current_node)
                word_stats = self.stopwords_class(language=self.language). \
                    get_stopword_count(paragraph_text)
                if word_stats.get_stopword_count() > minimum_stopword_count:
                    return True
                steps_away += 1
        return False

    def walk_siblings(self, node):
        return self.parser.previousSiblings(node)

    def add_siblings(self, top_node):
        baseline_score_siblings_para = self.get_siblings_score(top_node)
        results = self.walk_siblings(top_node)
        for current_node in results:
            ps = self.get_siblings_content(
                current_node, baseline_score_siblings_para)
            for p in ps:
                top_node.insert(0, p)
        return top_node

    def get_siblings_content(
            self, current_sibling, baseline_score_siblings_para):
        """Adds any siblings that may have a decent score to this node
        """
        if current_sibling.tag == 'p' and \
                        len(self.parser.getText(current_sibling)) > 0:
            e0 = current_sibling
            if e0.tail:
                e0 = copy.deepcopy(e0)
                e0.tail = ''
            return [e0]
        else:
            potential_paragraphs = self.parser.getElementsByTag(
                current_sibling, tag='p')
            if potential_paragraphs is None:
                return None
            else:
                ps = []
                for first_paragraph in potential_paragraphs:
                    text = self.parser.getText(first_paragraph)
                    if len(text) > 0:
                        word_stats = self.stopwords_class(
                            language=self.language). \
                            get_stopword_count(text)
                        paragraph_score = word_stats.get_stopword_count()
                        sibling_baseline_score = float(.30)
                        high_link_density = self.is_highlink_density(
                            first_paragraph)
                        score = float(baseline_score_siblings_para *
                                      sibling_baseline_score)
                        if score < paragraph_score and not high_link_density:
                            p = self.parser.createElement(
                                tag='p', text=text, tail=None)
                            ps.append(p)
                return ps

    def get_siblings_score(self, top_node):
        """We could have long articles that have tons of paragraphs
        so if we tried to calculate the base score against
        the total text score of those paragraphs it would be unfair.
        So we need to normalize the score based on the average scoring
        of the paragraphs within the top node.
        For example if our total score of 10 paragraphs was 1000
        but each had an average value of 100 then 100 should be our base.
        """
        base = 100000
        paragraphs_number = 0
        paragraphs_score = 0
        nodes_to_check = self.parser.getElementsByTag(top_node, tag='p')

        for node in nodes_to_check:
            text_node = self.parser.getText(node)
            word_stats = self.stopwords_class(language=self.language). \
                get_stopword_count(text_node)
            high_link_density = self.is_highlink_density(node)
            if word_stats.get_stopword_count() > 2 and not high_link_density:
                paragraphs_number += 1
                paragraphs_score += word_stats.get_stopword_count()

        if paragraphs_number > 0:
            base = paragraphs_score / paragraphs_number

        return base

    def update_score(self, node, add_to_score):
        """Adds a score to the gravityScore Attribute we put on divs
        we'll get the current score then add the score we're passing
        in to the current.
        """
        current_score = 0
        score_string = self.parser.getAttribute(node, 'gravityScore')
        if score_string:
            current_score = float(score_string)

        new_score = current_score + add_to_score
        self.parser.setAttribute(node, "gravityScore", str(new_score))

    def update_node_count(self, node, add_to_count):
        """Stores how many decent nodes are under a parent node
        """
        current_score = 0
        count_string = self.parser.getAttribute(node, 'gravityNodes')
        if count_string:
            current_score = int(count_string)

        new_score = current_score + add_to_count
        self.parser.setAttribute(node, "gravityNodes", str(new_score))

    def is_highlink_density(self, e):
        """Checks the density of links within a node, if there is a high
        link to text ratio, then the text is less likely to be relevant
        """
        links = self.parser.getElementsByTag(e, tag='a')
        if not links:
            return False

        text = self.parser.getText(e)
        words = [word for word in text.split() if word.isalnum()]
        if not words:
            return True
        words_number = float(len(words))
        sb = []
        for link in links:
            sb.append(self.parser.getText(link))

        link_text = ''.join(sb)
        link_words = link_text.split()
        num_link_words = float(len(link_words))
        num_links = float(len(links))
        link_divisor = float(num_link_words / words_number)
        score = float(link_divisor * num_links)
        if score >= 1.0:
            return True
        return False
        # return True if score > 1.0 else False

    def get_score(self, node):
        """Returns the gravityScore as an integer from this node
        """
        return self.get_node_gravity_score(node) or 0

    def get_node_gravity_score(self, node):
        gravity_score = self.parser.getAttribute(node, 'gravityScore')
        if not gravity_score:
            return None
        return float(gravity_score)

    def nodes_to_check(self, doc):
        """Returns a list of nodes we want to search
        on like paragraphs and tables
        """
        nodes_to_check = []
        for tag in ['p', 'pre', 'td']:
            items = self.parser.getElementsByTag(doc, tag=tag)
            nodes_to_check += items
        return nodes_to_check

    def is_table_and_no_para_exist(self, e):
        sub_paragraphs = self.parser.getElementsByTag(e, tag='p')
        for p in sub_paragraphs:
            txt = self.parser.getText(p)
            if len(txt) < 25:
                self.parser.remove(p)

        sub_paragraphs_2 = self.parser.getElementsByTag(e, tag='p')
        if len(sub_paragraphs_2) == 0 and e.tag != "td":
            return True
        return False

    def is_nodescore_threshold_met(self, node, e):
        top_node_score = self.get_score(node)
        current_node_score = self.get_score(e)
        threshold = float(top_node_score * .08)

        if (current_node_score < threshold) and e.tag != 'td':
            return False
        return True

    def post_cleanup(self, top_node):
        """Remove any divs that looks like non-content, clusters of links,
        or paras with no gusto; add adjacent nodes which look contenty
        """
        node = self.add_siblings(top_node)
        for e in self.parser.getChildren(node):
            e_tag = self.parser.getTag(e)
            if e_tag != 'p':
                if self.is_highlink_density(e):
                    self.parser.remove(e)
        return node
    def get_pdf_urls(self, article_url, doc):
        """
        提取页面中所有PDF链接，包括所有框架内的链接
        自动处理相对路径，基于当前文章URL进行拼接

        参数:
            article_url: 当前文章的URL，用于拼接相对路径
            doc: 解析后的HTML文档对象

        返回:
            set: 所有PDF链接的绝对路径集合
        """
        pdf_urls = set()

        # 1. 提取所有a标签中的链接
        a_tags = self.parser.getElementsByTag(doc, tag='a')
        for a_tag in a_tags:
            href = a_tag.get('href', '').strip()
            if href and href.lower().endswith('.pdf'):
                # 使用提供的prepare_url函数处理URL
                pdf_url = urls.prepare_url(href, article_url)
                if pdf_url:
                    pdf_urls.add(pdf_url)

        # 2. 提取所有iframe中的PDF链接
        iframe_tags = self.parser.getElementsByTag(doc, tag='iframe')
        for iframe_tag in iframe_tags:
            src = iframe_tag.get('src', '').strip()
            if src and src.lower().endswith('.pdf'):
                pdf_url = urls.prepare_url(src, article_url)
                if pdf_url:
                    pdf_urls.add(pdf_url)

        # 3. 提取所有frame中的PDF链接
        frame_tags = self.parser.getElementsByTag(doc, tag='frame')
        for frame_tag in frame_tags:
            src = frame_tag.get('src', '').strip()
            if src and src.lower().endswith('.pdf'):
                pdf_url = urls.prepare_url(src, article_url)
                if pdf_url:
                    pdf_urls.add(pdf_url)

        # 4. 检查所有object和embed标签（可能包含PDF）
        for tag in ['object', 'embed']:
            tags = self.parser.getElementsByTag(doc, tag=tag)
            for obj_tag in tags:
                data = obj_tag.get('data', '').strip()
                if data and data.lower().endswith('.pdf'):
                    pdf_url = urls.prepare_url(data, article_url)
                    if pdf_url:
                        pdf_urls.add(pdf_url)

                # 检查param标签中的PDF链接
                param_tags = self.parser.getElementsByTag(obj_tag, tag='param', attr='name', value='src')
                for param_tag in param_tags:
                    param_value = param_tag.get('value', '').strip()
                    if param_value and param_value.lower().endswith('.pdf'):
                        pdf_url = urls.prepare_url(param_value, article_url)
                        if pdf_url:
                            pdf_urls.add(pdf_url)

        return pdf_urls