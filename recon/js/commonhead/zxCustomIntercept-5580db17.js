/**
 * URL跳转拦截工具
 * 拦截范围：
 * window.open(url, '_blank') 跳转
 * window.top.open(url, '_blank') 跳转
 * <a>标签点击跳转（target="_blank"）
 * <form>表单提交跳转
 */
(function (window) {
  class ZXUrlIntercept {
    constructor(options = {}) {
      // 配置项：可根据需求调整
      this.config = {
        interceptForm: true,   // 是否拦截form提交
        ...options
      };

      // 状态管理：存储原生方法/事件处理器/检测标识
      this.state = {
        isInited: false,
        originalMethods: {    // 保存原生方法引用
          open: window.open.bind(window)
          // topOpen: window.top ? window.top.open.bind(window.top) : null
        },
        eventHandlers: {}    // 存储事件处理器，用于移除监听
      };

      // localStorage key
      const EXAM_PATH_LIST_KEY = 'zx_container_examPathList';
      const EXAM_WHITE_LIST_KEY = 'zx_container_examWhiteList';

      // 默认值
      const defaultExamPathList = [
        "/commonexam",
        "/webexam",
        "/htm-tricard",
        "/html-userplan",
        "/htm-freshscan",
        "/htm-freshreport",
        "/htm-exportpaper",
        "/activitystudy/tfb/htm-campusExamReport",
        "/automarkingteacher/report/englishSingleReport",
        "/htm-report-tool",
        "/htm-newsupervision",
        "/newprecision",
        "/htm-precision-agent",
        "/htm-new-workspace",
        "/api-classreport",
        "/usermanage",
        "/api-teacher"
      ];

      const defaultExamWhiteList = [
        'api-classreport/class/student/scorereport/reportTeacher'
      ];

      // 从 localStorage 读取数据，如果没有则使用默认值
      try {
        const storedPathList = this.getBestWindow().localStorage.getItem(EXAM_PATH_LIST_KEY);
        this.examPathList = storedPathList ? JSON.parse(storedPathList) : defaultExamPathList;
        console.log('读取 examPathList 完成', this.examPathList);
      } catch (error) {
        console.warn('读取 examPathList 失败，使用默认值:', error);
        this.examPathList = defaultExamPathList;
      }

      try {
        const storedWhiteList = this.getBestWindow().localStorage.getItem(EXAM_WHITE_LIST_KEY);
        this.examWhiteList = storedWhiteList ? JSON.parse(storedWhiteList) : defaultExamWhiteList;
        console.log('读取 examWhiteList 完成', this.examWhiteList);
      } catch (error) {
        console.warn('读取 examWhiteList 失败，使用默认值:', error);
        this.examWhiteList = defaultExamWhiteList;
      }
    }

    // ======================================
    // 【核心】自定义拦截处理逻辑
    // ======================================
    /**
     * 判断URL是否为非网页跳转（特殊协议或文件资源）
     * @param {string} url 待判断的URL
     * @returns {boolean} true=非网页跳转，false=网页跳转
     */
    isNotWebPageUrl(url) {
      if (!url) return false;

      // 1. 特殊协议处理：这些不是网页跳转，直接放行
      const nonWebProtocols = ['javascript:', 'mailto:', 'data:', 'blob:'];
      if (nonWebProtocols.some(protocol => url.startsWith(protocol))) {
        return true;
      }

      // 2. 文件资源处理：常见的文件格式直接放行（下载或预览，不是网页跳转）
      const fileExtensions = [
        '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', // 文档
        '.zip', '.rar', '.7z', '.tar', '.gz',                      // 压缩包
        '.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.bmp',  // 图片
        '.mp4', '.avi', '.mov', '.wmv', '.flv', '.mkv',            // 视频
        '.mp3', '.wav', '.flac', '.aac', '.ogg',                   // 音频
        '.txt', '.csv', '.json', '.xml'                            // 文本
      ];
      const urlLower = url.toLowerCase();
      if (fileExtensions.some(ext => urlLower.includes(ext))) {
        return true;
      }

      return false;
    }

    /**
     * 将 from_newcontainer=true 写入 URL：主文档 search → hash 内已有查询串 → 仅有 hash 路径（如 #/home）则挂在 hash 后 → 否则挂在主 URL 末尾（# 之前）
     * @param {URL} formatURL 已基于基址解析的 URL 对象
     */
    appendFromNewcontainerParam(formatURL) {
      const search = formatURL.search || '';
      const hasSearchParams = search.length > 1;
      const hash = formatURL.hash || '';
      const hasHashQuery = hash.includes('?');
      const hasHashPathOnly = hash.length > 1 && !hasHashQuery;

      if (hasSearchParams) {
        formatURL.searchParams.set('from_newcontainer', 'true');
        return;
      }
      if (hasHashQuery) {
        const qIndex = hash.indexOf('?');
        const hashBase = hash.slice(0, qIndex);
        const hashQs = hash.slice(qIndex + 1);
        const hashParams = new URLSearchParams(hashQs);
        hashParams.set('from_newcontainer', 'true');
        formatURL.hash = hashBase + '?' + hashParams.toString();
        return;
      }
      if (hasHashPathOnly) {
        formatURL.hash = `${hash}?from_newcontainer=true`;
        return;
      }
      formatURL.searchParams.set('from_newcontainer', 'true');
    }

    /**
    * 拦截到跳转操作后的统一处理方法
    * @param {string} url 目标跳转URL
    * @param {string} type 跳转类型（对应不同的跳转方法）
    * @returns {boolean} 是否允许跳转（true=放行，false=拦截）
    */
    handleIntercept(url, type) {
      console.warn(`[拦截到跳转] 类型：${type} → 目标URL：${url}`);
      // 拦截由主应用打开子应用
      if (window.__POWERED_BY_ZX_CONTAINER__ && this.getBestWindow() && this.getBestWindow()._ZX_CONTAINER_API_) {
        // 判断是否为非网页跳转（特殊协议或文件资源），直接放行
        if (this.isNotWebPageUrl(url)) {
          return true;
        }
        const formatURL = new URL(url, window.location.href);
        url = formatURL.href;
        if (type.includes('_blank')) {
          // 单个页面兼容，不拦截
          for (let i = 0; i < this.examWhiteList.length; i++) {
            const element = this.examWhiteList[i];
            if (url.includes(element)) {
              return true;
            }
          }
          // 考试打开新标签页的特殊处理
          let isExamPath = false;
          for (let index = 0; index < this.examPathList.length; index++) {
            const element = this.examPathList[index];
            if (url.includes(element)) {
              isExamPath = true
              break
            }
          }

          // 在已有拦截名单内 || 链接中带有zx_container，则拦截在新容器打开
          if (isExamPath || formatURL.search.includes('zx_container=true') || formatURL.hash.includes('zx_container=true')) {
            // 考试打开新标签页的特殊处理
            // 获取zx_menuId参数
            const hashQuery = formatURL.hash.includes('?') ? formatURL.hash.split('?')[1] : '';
            const searchParams = new URLSearchParams(formatURL.search || hashQuery);
            const zxMenuId = searchParams.get('zx_menuId');
            if (this.getBestWindow()._ZX_CONTAINER_API_) {
              // window.top.__skipTopOpenIntercept__ = true;
              this.getBestWindow()._ZX_CONTAINER_API_.openNewBlankWithAppEntry(url, zxMenuId, false)
            }
            return false
          }

          // 如果业务已经加了参数，不做干预拦截
          if (url.includes('from_newcontainer=true')) {
            return true;
          }

          // 添加来自新容器参数，使用新容器方法打开（按 search / hash 内查询 / 默认末尾 顺序写入）
          this.appendFromNewcontainerParam(formatURL);
          if (this.getBestWindow()._ZX_CONTAINER_API_) {
            // window.top.__skipTopOpenIntercept__ = true;
            this.getBestWindow()._ZX_CONTAINER_API_.openNewNativeBlankWithUrl(formatURL.href);
          }
          return false;
        }
        // 非新开页面直接允许跳转
        return true;
      } else {
        return true;
      }
    }

    // ======================================
    // 内部拦截实现
    // ======================================
    /**
    * 拦截<a>标签点击跳转
    */
    interceptATag(containerSelector) {
      const self = this;
      const container = containerSelector === 'document'
        ? document
        : document.querySelector(containerSelector);

      if (!container) return;

      this.state.eventHandlers.aClick = function (e) {
        const aTag = e.target.closest('a');
        if (aTag && aTag.href) {
          const target = aTag.target || '_self';

          let interceptType = 'a.tag.click._self';
          if (target === '_self' || target === '') {
            interceptType = 'a.tag.click._self';
          } else if (target === '_blank') {
            interceptType = 'a.tag.click._blank';
          }
          const allowJump = self.handleIntercept(aTag.href, interceptType);
          if (!allowJump) {
            e.preventDefault(); // 阻止原生跳转
          }
        }
      };
      // 捕获阶段监听，优先于页面内其他事件
      container.addEventListener('click', this.state.eventHandlers.aClick, true);
    }

    /**
    * 拦截<form>表单提交跳转
    */
    interceptFormSubmit(containerSelector) {
      if (!this.config.interceptForm) return;
      const self = this;
      const container = containerSelector === 'document'
        ? document
        : document.querySelector(containerSelector);

      if (!container) return;

      this.state.eventHandlers.formSubmit = function (e) {
        const form = e.target;
        if (form.action) {
          const allowJump = self.handleIntercept(form.action, form.target === '_blank' ? 'form.submit._blank' : 'form.submit');
          if (!allowJump) {
            e.preventDefault(); // 阻止表单提交跳转
          }
        }
      };
      container.addEventListener('submit', this.state.eventHandlers.formSubmit, true);
    }

    /**
    * 拦截window.open(url, target)跳转
    */
    interceptWindowOpen() {
      const self = this;
      window.open = function (url, target = '_blank', ...args) {
        // 根据target类型进行不同的拦截处理
        let interceptType = 'window.open';

        if (target === '_self' || target === '') {
          interceptType = 'window.open._self';
        } else if (target === '_blank') {
          interceptType = 'window.open._blank';
        }

        const allowJump = self.handleIntercept(url, interceptType);
        if (!allowJump) {
          return null; // 阻止跳转
        }
        // 放行
        return self.state.originalMethods.open(url, target, ...args);
      };
    }

    /**
    * 拦截window.top.open(url, target)跳转
    * 只拦截来自子应用的调用，主应用调用直接放行
    */
    interceptWindowTopOpen() {
      if (!window.top || !this.state.originalMethods.topOpen) {
        return; // 如果window.top不存在或无法访问，跳过拦截
      }
      const self = this;
      try {
        window.top.open = function (url, target = '_blank', ...args) {
          // 如果是内部调用（来自 handleIntercept），直接放行，避免二次拦截
          if (window.top.__skipTopOpenIntercept__) {
            window.top.__skipTopOpenIntercept__ = false;
            return self.state.originalMethods.topOpen(url, target, ...args);
          }

          // 根据target类型进行不同的拦截处理
          let interceptType = 'window.top.open';

          if (target === '_self' || target === '') {
            interceptType = 'window.top.open._self';
          } else if (target === '_blank') {
            interceptType = 'window.top.open._blank';
          }

          const allowJump = self.handleIntercept(url, interceptType);
          if (!allowJump) {
            return null; // 阻止跳转
          }
          // 放行
          return self.state.originalMethods.topOpen(url, target, ...args);
        };
      } catch (e) {
        console.warn('无法拦截window.top.open，可能存在跨域限制:', e);
      }
    }

    // ======================================
    // 对外暴露的初始化方法
    // ======================================
    /**
    * 初始化拦截（核心入口）
    * @param {string} containerSelector 监听容器选择器（默认document）
    */
    init(containerSelector = 'document') {
      if (!window.__POWERED_BY_WUJIE__ && !window.__POWERED_BY_ZX_CONTAINER__) {
        console.log('非新容器环境，URL拦截工具不需要初始化');
        return;
      }
      if (this.state.isInited) {
        console.warn('URL拦截工具已初始化，无需重复调用');
        return;
      }

      console.log('URL拦截工具初始化完成');
      // 拦截DOM相关跳转（a标签/form）
      this.interceptATag(containerSelector);
      this.interceptFormSubmit(containerSelector);
      // 拦截JS方法跳转（open）
      this.interceptWindowOpen();
      // top.open拦截有问题，暂时去除
      // this.interceptWindowTopOpen();

      this.state.isInited = true;
    }

    /**
     * 获取真实的主窗口
     * @returns 
     */
    getBestWindow() {
      try {
        let targetWindow;
        // 如果父级不是顶层窗口（说明 parent 还是 iframe）
        if (window.parent !== window.top) {
          // 直接用最顶层
          targetWindow = window.top;
        } else {
          // 父级就是顶层
          targetWindow = window.parent;
        }
        return targetWindow;
      } catch (e) { 
        return window.parent;
      }
    }
  }

  // 通知父应用加载完成
  try {
    if (window.parent && window.parent.zx_subAppReady) {
      window.parent.zx_subAppReady(window);
    } else if (window.top && window.top.zx_subAppReady) {
      // 兼容子应用iframe嵌套iframe场景
      window.top.zx_subAppReady(window);
    }
  } catch (e) { }
  // 导出类 + 单例（避免重复实例化）
  window.zxUrlIntercept = new ZXUrlIntercept();
  // 直接进行初始化
  window.zxUrlIntercept.init();
})(window); // 立即执行函数，绑定全局window对象