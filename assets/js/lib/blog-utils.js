/**
 * 博客工具函数
 * 包含容器切换、Markdown 渲染等通用功能
 */

// 容器切换函数
export function switchToList(dom) {
    dom.containers.list.classList.add('container-active');
    dom.containers.list.classList.remove('container-hidden');
    dom.containers.show.classList.add('container-hidden');
    dom.containers.show.classList.remove('container-active');
    dom.containers.edit.classList.add('container-hidden');
    dom.containers.edit.classList.remove('container-active');
}

export function switchToShow(blog, dom) {
    dom.containers.list.classList.add('container-hidden');
    dom.containers.list.classList.remove('container-active');
    dom.containers.show.classList.add('container-active');
    dom.containers.show.classList.remove('container-hidden');
    dom.containers.edit.classList.add('container-hidden');
    dom.containers.edit.classList.remove('container-active');

    // 隐藏左侧时间过滤器
    const sidebarLeft = document.querySelector('.sidebar-left');
    if (sidebarLeft) sidebarLeft.style.display = 'none';
}

// 加载博客内容
// options.content 可直接传入已加载的 Markdown（保存后立即刷新，避免再拉一次静态文件）
export function loadBlogContent(blog, dom, renderMarkdownFunc, options = {}) {
    // 显示加载状态
    dom.showLoading.style.display = 'block';
    dom.showContent.style.display = 'none';
    dom.showError.style.display = 'none';

    // 设置标题和标签
    dom.showTitle.textContent = blog.title;
    dom.showTags.innerHTML = '';
    (blog.tags || []).forEach(tag => {
        const tagElement = document.createElement('span');
        tagElement.className = 'tag';
        tagElement.textContent = tag;
        dom.showTags.appendChild(tagElement);
    });

    const renderMarkdownContent = (markdown) => {
        const html = renderMarkdownFunc(markdown);
        dom.showContent.innerHTML = html;

        // 代码高亮
        if (window.Prism) {
            Prism.highlightAll();
        }

        // 渲染数学公式并等待完成后显示内容
        const showContent = () => {
            dom.showLoading.style.display = 'none';
            dom.showContent.style.display = 'block';
        };

        if (window.MathJax) {
            const renderMath = () => {
                if (window.MathJax.typesetPromise) {
                    return window.MathJax.typesetPromise([dom.showContent])
                        .then(() => {
                            showContent();
                        })
                        .catch(err => {
                            console.warn('MathJax渲染警告:', err);
                            showContent();
                        });
                }
                showContent();
                return Promise.resolve();
            };

            if (window.MathJax.startup && window.MathJax.startup.promise) {
                window.MathJax.startup.promise
                    .then(renderMath)
                    .catch(err => {
                        console.warn('MathJax初始化警告:', err);
                        showContent();
                    });
            } else if (window.MathJax.typesetPromise) {
                setTimeout(() => {
                    renderMath();
                }, 100);
            } else {
                showContent();
            }
        } else {
            showContent();
        }
    };

    if (typeof options.content === 'string') {
        renderMarkdownContent(options.content);
        return;
    }

    // 带时间戳，绕过 Pages/CDN 缓存，保证刚提交的文章也能读到新内容
    fetch(`${blog.path}?t=${Date.now()}`, { cache: 'no-store' })
        .then(res => {
            if (!res.ok) throw new Error(`加载失败: ${res.statusText}`);
            return res.text();
        })
        .then(markdown => {
            renderMarkdownContent(markdown);
        })
        .catch(err => {
            console.error('加载博客内容失败:', err);
            dom.showLoading.style.display = 'none';
            dom.showError.textContent = `加载失败: ${err.message}`;
            dom.showError.style.display = 'block';
        });
}

/**
 * Markdown 渲染：先处理 ~~~~ 围栏代码块，再交给 showdown，
 * 最后用 DOMPurify 清洗，避免文章内容注入脚本（存储型 XSS）。
 * @param {string} markdownContent
 * @returns {string}
 */
export function renderMarkdown(markdownContent) {
    // 处理代码块
    let processedContent = String(markdownContent ?? '')
        .replace(/~~~~\{(.*?)\}\n([\s\S]*?)~~~~/g, (match, lang, code) => {
            return `<pre><code class="language-${escapeHtml(lang.trim())}">${escapeHtml(code)}</code></pre>`;
        })
        .replace(/~~~~\n([\s\S]*?)~~~~/g, (match, code) => {
            return `<pre><code>${escapeHtml(code)}</code></pre>`;
        });

    // 把公式先摘出来占位：showdown 会把 s_1 里的下划线当强调、把表格里的 | 当分隔符，
    // 数学内容（尤其矩阵/下标/绝对值符号）必须整段跳过 Markdown 处理
    const protectedMath = protectMath(processedContent);
    processedContent = protectedMath.text;

    // 使用showdown转换为HTML
    const converter = new showdown.Converter({
        tables: true,
        tasklists: true,
        strikethrough: true,
        ghCodeBlocks: true
    });
    let html = converter.makeHtml(processedContent);

    if (window.DOMPurify) {
        html = window.DOMPurify.sanitize(html, {
            ADD_ATTR: ['target', 'rel'],
            ADD_TAGS: ['iframe'] // 允许嵌入视频等，属性仍会被清洗
        });
    } else {
        console.warn('DOMPurify 未加载，Markdown 输出未经清洗');
    }

    // 净化之后再放回公式原文（放回前先转义，DOMPurify 不会误判公式里的 < 为标签）
    const restoredHtml = protectedMath.restore(html);

    // 表格套一层横向滚动容器，宽表（参数对比表）在窄屏下不撑破正文
    return restoredHtml
        .replace(/<table>/g, '<div class="table-wrap"><table>')
        .replace(/<\/table>/g, '</table></div>');
}

// 公式占位：$$...$$ 与 $...$ 统一换成 %%MATHn%%，渲染完再原样填回
function protectMath(text) {
    const store = [];
    const token = index => `%%MATH${index}%%`;

    let output = String(text).replace(/\$\$([\s\S]+?)\$\$/g, (match, body) => {
        store.push(match);
        return token(store.length - 1);
    });

    // 行内公式：$ 后不能是空白，结尾 $ 前不能是空白，避免把 "$100 和 $200" 之类误判
    output = output.replace(/\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g, (match) => {
        store.push(match);
        return token(store.length - 1);
    });

    return {
        text: output,
        restore(html) {
            return String(html).replace(/%%MATH(\d+)%%/g, (match, index) => {
                const math = store[Number(index)];
                return math === undefined ? match : escapeHtml(math);
            });
        }
    };
}

/**
 * HTML 转义
 * @param {string} text
 * @returns {string}
 */
export function escapeHtml(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}
