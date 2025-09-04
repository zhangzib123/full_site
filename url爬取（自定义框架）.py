import html
import logging
import os
import re
import sys
import threading
import time
from typing import Union, List
from urllib.parse import urljoin, urlparse, urlunparse, parse_qs

from DrissionPage import ChromiumPage, ChromiumOptions
from bs4 import BeautifulSoup  # 需要BeautifulSoup库

# 目标路径放到最前面，优先搜索
# 获取当前文件所在的目录（即脚本运行的同级文件夹）
current_dir = os.path.dirname(os.path.abspath(__file__))
# 将同级文件夹添加到搜索路径最前面
sys.path.insert(0, current_dir)

# 现在可以从指定路径导入newspaper模块了
from newspaper import Article
import newspaper
print("使用的newspaper模块路径：", newspaper.__file__)

# 先配置并获取logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
class Full_stack_collection:
    def __init__(self, url=None):
        # 信息源id 信息源名称
        self.pSid = 123456
        self.infoSourceName = "全站采集"
        """ 栏目配置信息 """
        # 栏目id 栏目名称
        self.sid = 234567
        self.columnName = "新华网"
        # 栏目编码
        self.code = 345678
        # 栏目地址
        self.columnAddress =url

        self.base_dir = os.getcwd()
    def get_driver(self):
        co = ChromiumOptions().auto_port().set_browser_path(
            r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
        # 创建驱动实例
        driver = ChromiumPage(addr_or_opts=co)
        return driver

    def get_all_links(self, url, driver=None, html=None):
        """
        提取页面中的所有有效链接
        :param url: URL字符串（必须传入）
        :param driver: 浏览器驱动（可选，当需要通过URL获取页面时传入）
        :param html: HTML内容字符串（可选）
        :return: 去重后的绝对URL列表
        """
        # 检查URL是否传入
        if not url:
            print("错误：必须传入url参数")
            return []

        # 根据处理HTML内容的情况
        if html is not None:
            # 解析HTML内容
            soup = BeautifulSoup(html, 'html.parser')
            # 获取所有a标签并提取href属性
            hrefs = [tag.get('href', '') for tag in soup.find_all('a')]
        else:
            # 处理URL的情况（没有提供HTML内容时）
            if not driver:
                print("错误：当不传入html参数时，必须提供driver")
                return []

            driver.get(url)
            time.sleep(5)  # 等待页面加载
            # 获取所有a标签并提取href
            a_elements = driver.eles('t:a')
            hrefs = [element.attr('href') for element in a_elements]

        # 提取并处理链接
        links = []
        for href in hrefs:
            # 过滤空值、锚点、脚本链接、邮件链接和电话链接
            if not href or href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
                continue

            # 转换为绝对URL（使用传入的url作为基础URL）
            absolute_url = self.convert_relative_to_absolute(url, href)
            links.append(absolute_url)

        # 去重处理
        unique_links = list(set(links))
        print(f"页面上去重后的url数量为：{len(unique_links)}")
        return self.classify_urls(unique_links)

    def convert_relative_to_absolute(self,base_url, relative_url):
        """
        将相对路径URL转换为绝对路径URL，并进行标准化处理

        参数:
            base_url: 基础URL，用于拼接相对路径
            relative_url: 相对路径URL

        返回:
            处理后的绝对路径URL，如果处理失败返回空字符串
        """
        # 定义常见的文件后缀（覆盖主流网页格式，可按需扩展）
        COMMON_FILE_SUFFIXES = (
            '.html', '.htm', '.php', '.jsp', '.asp', '.aspx',
            '.shtml', '.xhtml', '.xml', '.json', '.txt',
            '.pdf', '.doc', '.docx', '.xls', '.xlsx'
        )

        def is_file_url(parsed_url):
            """判断URL是否为文件型（基于路径是否含文件后缀）"""
            path = parsed_url.path.strip()
            # 路径为空（仅域名）→ 不是文件
            if not path:
                return False
            # 路径含常见文件后缀 → 是文件
            return any(path.endswith(suffix) for suffix in COMMON_FILE_SUFFIXES)

        def normalize_url(parsed_url):
            """标准化URL：目录补 /，文件去多余 /"""
            path = parsed_url.path.strip()
            if not path:  # 路径为空（如 http://example.com），返回原结构
                return parsed_url

            if is_file_url(parsed_url):
                # 文件型URL：去除末尾多余的 /（如 /a.html/ → /a.html）
                if path.endswith('/'):
                    path = path[:-1]
            else:
                # 目录型URL：补全末尾的 /（如 /yjkx → /yjkx/）
                if not path.endswith('/'):
                    path = path + '/'

            # 重新构造URL（保留原协议、域名、查询参数等，仅修改path）
            return parsed_url._replace(path=path)

        try:
            if base_url is not None and relative_url:
                # 步骤1：解析并标准化 base_url（补全目录 / 或去除文件多余 /）
                parsed_base = urlparse(base_url)
                normalized_base = normalize_url(parsed_base)
                normalized_base_url = urlunparse(normalized_base)

                # 步骤2：用标准化后的 base_url 拼接相对URL
                absolute_url = urljoin(normalized_base_url, relative_url)

                # 步骤3：标准化拼接后的URL（避免相对URL带来的格式问题）
                parsed_absolute = urlparse(absolute_url)
                normalized_absolute = normalize_url(parsed_absolute)
                absolute_url = urlunparse(normalized_absolute)

                return absolute_url
            elif relative_url:
                # 无 base_url 时，直接标准化当前URL
                parsed_url = urlparse(relative_url)
                normalized_url = normalize_url(parsed_url)
                return urlunparse(normalized_url)
            else:
                return ""

        except (ValueError, AttributeError) as e:
            print(f'URL处理失败：relative_url={relative_url}, base_url={base_url}, 错误={str(e)}')
            return ""

    def classify_urls(self, url_list):
        """
        将URL列表分类为详情页和列表/首页

        参数:
            url_list: URL字符串列表

        返回:
            一个元组，包含两个列表:
            - 第一个列表包含所有详情页URL
            - 第二个列表包含所有列表页和首页URL
        """
        detail_pages = []
        list_or_home_pages = []

        # 常见的列表页路径模式
        list_patterns = [
            r'/list', r'/category', r'/categories', r'/catalog',
            r'/browse', r'/search', r'/results', r'/products',
            r'/items', r'/posts', r'/articles', r'/news',
            r'/tags', r'/topics', r'/collections', r'/series',
            r'/albums', r'/groups', r'/genres', r'/types'
        ]

        # 常见的分页参数
        pagination_params = ['page', 'p', 'page_num', 'pageNo', 'pagenum', 'page_index']

        # 常见的详情页参数
        detail_params = ['id', 'itemid', 'productid', 'articleid', 'postid', 'newsid', 'aid', 'nid']

        # 常见的详情页文件扩展名
        detail_extensions = ['.html', '.htm', '.shtml', '.php', '.asp', '.aspx', '.jsp']

        for url in url_list:
            # 解析URL
            parsed = urlparse(url)
            path = parsed.path.lower()
            query = parsed.query.lower()
            query_params = parse_qs(parsed.query)

            # 检查是否包含 index 关键词（优先判断）
            has_index = 'index' in path.lower()

            # 如果包含index，直接归为列表/首页（可根据需要调整这个强制规则）
            # if has_index:
            #     list_or_home_pages.append(url)
            #     continue

            # 判断是否为首页
            if path in ['', '/'] and not query:
                list_or_home_pages.append(url)
                continue

            # 1. 检查文件扩展名（详情页特征）
            has_detail_ext = any(path.endswith(ext) for ext in detail_extensions)

            # 2. 检查是否包含数字ID模式（常见于详情页）
            has_numeric_id = bool(re.search(r'/\d{3,}(?:$|\/|\.)', path))
            has_uuid_like_id = bool(re.search(r'/[a-f0-9]{8,}(?:$|\/|\.)', path, re.I))

            # 3. 检查是否包含常见的详情页路径模式
            has_detail_path = bool(re.search(
                r'/detail|/view|/item|/product|/post|/article|/news/\d+|'
                r'/info|/content|/single|/entry|/show',
                path
            ))

            # 4. 检查查询参数中是否有详情页标识
            has_detail_param = any(param in query_params for param in detail_params)

            # 5. 检查是否包含列表页模式
            has_list_path = any(pattern in path for pattern in list_patterns)

            # 6. 检查是否有分页参数（通常是列表页）
            has_pagination = any(param in query_params for param in pagination_params)

            # 7. 检查是否有排序或筛选参数（通常是列表页）
            has_filter_params = bool(re.search(r'sort|order|filter|limit|offset|per_page', query))

            # 8. 检查是否有搜索关键词参数（通常是列表页）
            has_search_param = bool(re.search(r'q=|query=|keyword=', query))

            # 9. 检查URL深度
            path_segments = [s for s in path.split('/') if s]
            path_depth = len(path_segments)

            # 综合判断：计算详情页特征分数
            detail_score = 0
            if has_detail_ext:
                detail_score += 3
            if has_numeric_id or has_uuid_like_id:
                detail_score += 3
            if has_detail_path:
                detail_score += 2
            if has_detail_param:
                detail_score += 2
            if path_depth >= 3:
                detail_score += 1

            # 计算列表页特征分数（显著提高index的权重）
            list_score = 0
            if has_list_path:
                list_score += 3
            # 大幅提高index关键词的权重，确保能覆盖详情页特征
            if has_index:
                list_score += 5  # 提高到5分，确保能覆盖大多数详情页特征
            if has_pagination:
                list_score += 2
            if has_filter_params or has_search_param:
                list_score += 2
            if path_depth <= 2:
                list_score += 1

            # 确定最终分类
            if detail_score > list_score:
                detail_pages.append(url)
            else:
                list_or_home_pages.append(url)

        return detail_pages, list_or_home_pages

    def article_parsing(self,article_driver,article_url,article_url_button=False):
        article = Article(article_url, keep_article_html=True)
        article_driver.get(article.url)
        raw_html =article_driver.html  # raw_html是普通字符串
        # 3. 正确调用unescape：通过html模块，传入字符串（关键！）
        processed_html = html.unescape(raw_html)
        article.set_html(processed_html)
        article.parse()
        # 关键修改：通过文章标题检测语言
        title = article.title or ""
        # 提取文章信息
        publish_date = article.publish_date.strftime("%Y-%m-%d %H:%M:%S") if article.publish_date else None
        content = article.text

        # 处理带标签的正文
        raw_html = article.article_html or ""
        content_with_tag = html.unescape(raw_html)
        content_with_tag = re.sub(r'[\u2003\u3000]', ' ', content_with_tag)
        pdf = article.pdf_urls
        # 构建文章信息字典
        doc_info = {
            'pSid': self.pSid,
            # 'uniqueCode':utils.get_uniqueCode(),
            'webSiteName': self.infoSourceName,
            'sid':self.sid,
            'code': self.code,
            'siteName':self.columnName,
            'columnAddress': self.columnAddress,#固定写死了，并不是这篇文章的url从哪里提取到的，追溯不到上一级
            'title': title,
            'sourceAddress': article_url,
            'publishDate': publish_date,
            'content': content,
            'contentWithTag': content_with_tag,
            "fileList": pdf
        }
        print(doc_info)
        if article_url_button:
            detail_urls,list_urls=self.get_all_links(article_url,html=raw_html)
            return detail_urls,list_urls
        else:
            return [],[]

    def list_create_or_override(self, depth: int) -> None:
        """列表页：创建或覆盖文件，写入初始层级标题和种子URL"""
        # 创建列表页专用目录（data_url/list）
        target_dir = os.path.join(self.base_dir, 'data_url', 'list')
        os.makedirs(target_dir, exist_ok=True)  # 目录不存在则创建，存在则忽略

        # 定义文件名（信息源名称 + 固定后缀）
        filename = f"{self.columnName}_list_data.txt"
        target_path = os.path.join(target_dir, filename)

        # 准备文件内容：层级标题 + 初始种子URL
        content = [
            f"种子url第{depth}层获取到的url",  # 层级标题行
            self.columnAddress  # 初始URL行
        ]

        # 覆盖写入文件（若文件已存在则清空重写）
        with open(target_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(content))
        logger.info(f"列表页文件已创建/覆盖: {target_path}")

    def list_read_prev_and_append_title(self, depth: int) -> List[str]:
        """列表页：读取上一层级URL，追加新层级标题，返回上一层URL列表"""
        # 定位文件路径
        target_dir = os.path.join(self.base_dir, 'data_url', 'list')
        filename = f"{self.columnName}_list_data.txt"
        target_path = os.path.join(target_dir, filename)

        # 读取上一层级的所有URL（最后一个标题下的URL）
        prev_urls = self._get_previous_urls(target_path)

        # 追加新的层级标题（若文件存在）
        if os.path.exists(target_path):
            with open(target_path, 'a', encoding='utf-8') as f:
                f.write(f"\n种子url第{depth}层获取到的url")  # 标题前自动换行，与上批URL分隔
            logger.info(f"列表页已追加第{depth}层标题: {target_path}")
        else:
            logger.warning("列表页文件不存在，无法追加标题（请先调用list_create_or_override创建文件）")

        return prev_urls  # 返回上一层级的URL列表

    def list_append_unique_urls(self, url_data: Union[str, List[str]]) -> None:
        """列表页：追加不重复的URL（自动过滤文件中已存在的URL）"""
        target_dir = os.path.join(self.base_dir, 'data_url', 'list')
        filename = f"{self.columnName}_list_data.txt"
        self._append_unique_urls(target_dir, filename, url_data, "列表页")
    def detail_create_or_override(self, depth: int) -> None:
        """详情页：创建或覆盖文件，写入初始层级标题和空初始URL行（与list区别）"""
        # 创建详情页专用目录（data_url/detail，与list目录区分）
        target_dir = os.path.join(self.base_dir, 'data_url', 'detail')
        os.makedirs(target_dir, exist_ok=True)  # 目录不存在则创建，存在则忽略

        # 定义文件名：信息源名称 + _detail_data.txt（替换list为detail）
        filename = f"{self.columnName}_detail_data.txt"
        target_path = os.path.join(target_dir, filename)

        # 准备文件内容：层级标题行 + 空初始URL行（按需求初始URL为空）
        content = [
            f"种子url第{depth}层获取到的url",  # 层级标题格式与list保持一致
            ""  # 初始URL行为空（核心差异点）
        ]

        # 覆盖写入文件（若文件已存在则清空重写）
        with open(target_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(content))
        logger.info(f"详情页文件已创建/覆盖: {target_path}")

    def detail_read_prev_and_append_title(self, depth: int) -> List[str]:
        """详情页：读取上一层级URL，追加新层级标题，返回上一层URL列表"""
        # 定位详情页文件路径
        target_dir = os.path.join(self.base_dir, 'data_url', 'detail')
        filename = f"{self.columnName}_detail_data.txt"
        target_path = os.path.join(target_dir, filename)

        # 读取上一层级的所有URL（最后一个标题下的URL）
        prev_urls = self._get_previous_urls(target_path)

        # 追加新的层级标题（若文件存在）
        if os.path.exists(target_path):
            with open(target_path, 'a', encoding='utf-8') as f:
                f.write(f"\n种子url第{depth}层获取到的url")  # 标题前自动换行，与上批URL分隔
            logger.info(f"详情页已追加第{depth}层标题: {target_path}")
        else:
            logger.warning("详情页文件不存在，无法追加标题（请先调用detail_create_or_override创建文件）")

        return prev_urls  # 返回上一层级的URL列表

    def detail_append_unique_urls(self, url_data: Union[str, List[str]]) -> None:
        """详情页：追加不重复的URL（逻辑与list_append_unique_urls完全一致，仅路径/文件名不同）"""
        # 详情页目录和文件名（替换list为detail）
        target_dir = os.path.join(self.base_dir, 'data_url', 'detail')
        filename = f"{self.columnName}_detail_data.txt"
        # 直接复用内部通用方法，仅传入detail相关参数和标识
        self._append_unique_urls(target_dir, filename, url_data, "详情页")
    # 内部辅助方法：读取文件中最后一个标题下的URL
    def _get_previous_urls(self, file_path: str) -> List[str]:
        if not os.path.exists(file_path):
            return []  # 文件不存在，返回空列表

        # 读取文件内容并过滤空行
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = [line.strip() for line in f if line.strip()]

        # 匹配所有层级标题行（格式：种子url第X层获取到的url）
        title_pattern = re.compile(r'^种子url第\d+层获取到的url$')
        title_indices = [i for i, line in enumerate(lines) if title_pattern.match(line)]

        if not title_indices:
            return []  # 无标题行，返回空列表

        # 提取最后一个标题之后的所有行（即上一层级的URL）
        last_title_index = title_indices[-1]
        return lines[last_title_index + 1:]

    # 内部辅助方法：通用的URL去重追加逻辑
    def _append_unique_urls(self, target_dir: str, filename: str,
                            url_data: Union[str, List[str]], page_type: str) -> None:
        # 确保目录存在
        os.makedirs(target_dir, exist_ok=True)
        target_path = os.path.join(target_dir, filename)

        # 检查文件是否存在
        if not os.path.exists(target_path):
            logger.warning(f"{page_type}文件不存在，无法追加URL（请先创建文件）: {target_path}")
            return

        # 处理输入的URL数据（统一转为列表并过滤无效值）
        if isinstance(url_data, str):
            # 单个URL：去除空格，若为空则忽略
            url_list = [url_data.strip()] if url_data.strip() else []
        elif isinstance(url_data, list):
            # 列表URL：过滤空值和空格
            url_list = [url.strip() for url in url_data if url.strip()]
        else:
            raise ValueError(f"{page_type}URL数据类型错误，必须是字符串或列表")

        if not url_list:
            logger.warning(f"{page_type}没有有效的URL可追加")
            return

        # 读取文件中已存在的所有URL（排除标题行）
        with open(target_path, 'r', encoding='utf-8') as f:
            lines = [line.strip() for line in f if line.strip()]
        title_pattern = re.compile(r'^种子url第\d+层获取到的url$')
        existing_urls = {line for line in lines if not title_pattern.match(line)}

        # 筛选出不存在的新URL
        new_urls = [url for url in url_list if url not in existing_urls]

        if not new_urls:
            logger.info(f"{page_type}所有URL均已存在，无需追加")
            return

        # 追加新URL到文件（每个URL单独一行）
        with open(target_path, 'a', encoding='utf-8') as f:
            f.write('\n' + '\n'.join(new_urls))  # 自动添加换行分隔
        logger.info(f"{page_type}已追加{len(new_urls)}个新URL: {target_path}")

# 示例用法
if __name__ == "__main__":
    spider = Full_stack_collection(url='http://www.news.cn/')

    # 只创建一次driver实例
    driver = spider.get_driver()
    article_driver = spider.get_driver()
    depth = 1

    spider.list_create_or_override(depth)
    spider.detail_create_or_override(depth)


    def process_list_urls(url_list, driver):
        """处理列表页URL的线程函数"""
        for url in url_list:
            detail_urls, list_urls = spider.get_all_links(url, driver=driver)
            spider.list_append_unique_urls(list_urls)
            spider.detail_append_unique_urls(detail_urls)


    def process_article_urls(article_url_list, article_driver):
        """处理文章URL的线程函数"""
        for article_url in article_url_list:
            article_detail_urls, article_list_urls = spider.article_parsing(article_driver, article_url)
            print(article_detail_urls, article_list_urls)
            spider.list_append_unique_urls(article_list_urls)
            spider.detail_append_unique_urls(article_detail_urls)


    while depth <= 3:
        depth += 1

        url_list = spider.list_read_prev_and_append_title(depth)
        article_url_list = spider.detail_read_prev_and_append_title(depth)

        # 创建两个线程分别处理两个循环
        list_thread = threading.Thread(target=process_list_urls, args=(url_list, driver))
        article_thread = threading.Thread(target=process_article_urls, args=(article_url_list, article_driver))

        # 启动线程
        list_thread.start()
        article_thread.start()

        # 等待两个线程完成
        list_thread.join()
        article_thread.join()








