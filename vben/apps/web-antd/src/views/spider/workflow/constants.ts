export interface NodeFieldSchema {
  default?: any;
  enum?: string[];
  help?: string;
  placeholder?: string;
  title: string;
  type: 'array' | 'boolean' | 'number' | 'object' | 'string';
}

export interface NodeSpec {
  category: string;
  color: string;
  configSchema?: Record<string, NodeFieldSchema>;
  description: string;
  icon: string;
  label: string;
  maxLoops?: number;
  outputs: string[];
  type: string;
}

/**
 * 内置节点目录（后端 /system/nodes 可用时以服务端为准）
 */
export const NODE_CATALOG: NodeSpec[] = [
  {
    type: 'flow.start', label: '开始', category: '流程', color: '#22c55e', icon: '▶',
    description: '工作流入口，可带入初始 URL / 变量', outputs: ['success'],
    configSchema: {
      url: { type: 'string', title: '起始 URL', placeholder: 'https://example.com/list' },
      vars: { type: 'array', title: '初始变量' },
    },
  },
  {
    type: 'flow.end', label: '结束', category: '流程', color: '#22c55e', icon: '■',
    description: '工作流出口，回写统计与断点', outputs: ['success'], configSchema: {},
  },
  {
    type: 'http.request', label: 'HTTP 请求', category: '采集', color: '#3b82f6', icon: '🌐',
    description: 'HTTPX 抓取静态页面或接口', outputs: ['success', 'error'],
    configSchema: {
      url: { type: 'string', title: 'URL', placeholder: '{{vars.next_url}}' },
      method: { type: 'string', title: '方法', enum: ['GET', 'POST', 'PUT', 'DELETE'], default: 'GET' },
      headers: { type: 'object', title: '请求头' },
      params: { type: 'object', title: '查询参数' },
      body: { type: 'string', title: '请求体' },
      body_type: { type: 'string', title: '请求体类型', enum: ['form', 'json'] },
      timeout: { type: 'number', title: '超时(秒)', default: 30 },
    },
  },
  {
    type: 'http.detail', label: '详情页补全', category: '采集', color: '#3b82f6', icon: '📰',
    description: '逐条访问当前记录的详情页，提取正文等字段并合并到记录',
    outputs: ['success'],
    configSchema: {
      url_template: { type: 'string', title: '详情 URL 模板', placeholder: '{{record.url}}' },
      url_field: { type: 'string', title: '链接字段', default: 'url' },
      mode: { type: 'string', title: '解析模式', enum: ['html', 'json'], default: 'html' },
      fields: { type: 'array', title: '详情字段规则' },
      headers: { type: 'object', title: '请求头' },
      method: { type: 'string', title: '方法', enum: ['GET', 'POST'], default: 'GET' },
      timeout: { type: 'number', title: '单条超时(秒)', default: 20 },
      limit: { type: 'number', title: '最多补全条数', default: 100 },
      delay_ms: { type: 'number', title: '请求间隔(毫秒)', default: 100 },
      overwrite: { type: 'boolean', title: '覆盖已有字段', default: false },
    },
  },
  {
    type: 'api.request', label: 'API 采集', category: '采集', color: '#0ea5e9', icon: '🔌',
    description: '配置方法/参数/JSON 路径，适合公开或已授权接口', outputs: ['success', 'error'],
    configSchema: {
      url: { type: 'string', title: '接口 URL' },
      method: { type: 'string', title: '方法', enum: ['GET', 'POST'], default: 'GET' },
      headers: { type: 'object', title: '请求头' },
      params: { type: 'object', title: '参数' },
      json: { type: 'object', title: 'JSON Body' },
      json_path: { type: 'string', title: '结果 JSONPath', placeholder: '$.data.list' },
    },
  },
  {
    type: 'api.paginate', label: 'API 游标分页', category: '采集', color: '#0ea5e9', icon: '🔁',
    description: '按 page/offset/cursor 生成下一页请求', outputs: ['has_next', 'done'], maxLoops: 500,
    configSchema: {
      url: { type: 'string', title: '基础 URL' },
      page_param: { type: 'string', title: '页码参数', default: 'page' },
      cursor_path: { type: 'string', title: '游标路径', placeholder: '$.data.next_cursor' },
      max_pages: { type: 'number', title: '最大页数', default: 20 },
    },
  },
  {
    type: 'browser.goto', label: '浏览器访问', category: '浏览器', color: '#8b5cf6', icon: '🖥',
    description: 'Playwright 打开页面，等待元素与登录态注入', outputs: ['success', 'error'],
    configSchema: {
      url: { type: 'string', title: 'URL', placeholder: '{{vars.start_url}}' },
      wait_until: { type: 'string', title: '等待策略', enum: ['load', 'domcontentloaded', 'networkidle'], default: 'domcontentloaded' },
      wait_for: { type: 'string', title: '等待元素', placeholder: '.list-item' },
      timeout: { type: 'number', title: '超时(ms)', default: 30000 },
    },
  },
  {
    type: 'browser.wait', label: '等待元素', category: '浏览器', color: '#8b5cf6', icon: '⏳',
    description: '等待元素可见/消失或网络空闲', outputs: ['success', 'timeout'],
    configSchema: {
      selector: { type: 'string', title: '选择器' },
      state: { type: 'string', title: '状态', enum: ['attached', 'visible', 'hidden'], default: 'visible' },
      network_idle: { type: 'boolean', title: '等待网络空闲', default: false },
      timeout: { type: 'number', title: '超时(ms)', default: 20000 },
      frame: { type: 'string', title: 'iframe 选择器' },
    },
  },
  {
    type: 'browser.click', label: '点击', category: '浏览器', color: '#8b5cf6', icon: '👆',
    description: '点击元素，支持序号与 iframe', outputs: ['success', 'error'],
    configSchema: {
      selector: { type: 'string', title: '选择器' },
      nth: { type: 'number', title: '序号', default: 0 },
      frame: { type: 'string', title: 'iframe 选择器' },
      wait_after: { type: 'number', title: '点击后等待(秒)', default: 1 },
    },
  },
  {
    type: 'browser.input', label: '输入', category: '浏览器', color: '#8b5cf6', icon: '⌨',
    description: '填写输入框，可触发回车', outputs: ['success', 'error'],
    configSchema: {
      selector: { type: 'string', title: '选择器' },
      value: { type: 'string', title: '内容', placeholder: '{{params.keyword}}' },
      press_enter: { type: 'boolean', title: '回车提交', default: false },
    },
  },
  {
    type: 'browser.scroll', label: '滚动', category: '浏览器', color: '#8b5cf6', icon: '🖱',
    description: '滚动触发无限加载', outputs: ['success'],
    configSchema: {
      mode: { type: 'string', title: '模式', enum: ['bottom', 'pixels'], default: 'bottom' },
      times: { type: 'number', title: '次数', default: 2 },
      pixels: { type: 'number', title: '像素', default: 2000 },
      delay: { type: 'number', title: '间隔(秒)', default: 0.8 },
    },
  },
  {
    type: 'browser.screenshot', label: '截图', category: '浏览器', color: '#8b5cf6', icon: '📸',
    description: '保存页面或元素截图（审计留档）', outputs: ['success'],
    configSchema: {
      selector: { type: 'string', title: '元素选择器（空=整页）' },
      filename: { type: 'string', title: '文件名' },
      full_page: { type: 'boolean', title: '整页截图', default: false },
    },
  },
  {
    type: 'browser.evaluate', label: '执行脚本', category: '浏览器', color: '#8b5cf6', icon: '{}',
    description: '在页面上下文执行 JS', outputs: ['success', 'error'],
    configSchema: { script: { type: 'string', title: 'JavaScript', default: 'document.title' } },
  },
  {
    type: 'extract.list', label: '列表提取', category: '提取', color: '#10b981', icon: '☰',
    description: '选择列表容器 + 字段，逐项提取为记录', outputs: ['success', 'empty'],
    configSchema: {
      container: { type: 'string', title: '列表项选择器', placeholder: 'article.item' },
      fields: { type: 'array', title: '字段列表' },
    },
  },
  {
    type: 'extract.fields', label: '字段提取', category: '提取', color: '#10b981', icon: '📋',
    description: '提取单个页面的字段', outputs: ['success', 'empty'],
    configSchema: { fields: { type: 'array', title: '字段列表' } },
  },
  {
    type: 'extract.links', label: '链接提取', category: '提取', color: '#10b981', icon: '🔗',
    description: '提取详情页链接供循环访问', outputs: ['success', 'empty'],
    configSchema: {
      selector: { type: 'string', title: '链接选择器', default: 'a' },
      attr: { type: 'string', title: '属性', default: 'href' },
      pattern: { type: 'string', title: 'URL 正则过滤' },
      limit: { type: 'number', title: '数量上限', default: 20 },
    },
  },
  {
    type: 'extract.json', label: 'JSON 提取', category: '提取', color: '#10b981', icon: '🧩',
    description: '按 JSONPath 提取列表/字段', outputs: ['success', 'empty'],
    configSchema: {
      source: { type: 'string', title: '数据来源', placeholder: '留空自动识别上游 JSON' },
      path: { type: 'string', title: '列表路径', placeholder: '$.data.items' },
      fields: { type: 'array', title: '字段映射' },
      lists: { type: 'array', title: '多个列表的独立提取规则' },
      filter: { type: 'object', title: '所选记录' },
    },
  },
  {
    type: 'paginate', label: '自动翻页', category: '分页', color: '#ec4899', icon: '📄',
    description: '识别下一页/页码/无限滚动，支持最大页数与重复页检测', outputs: ['has_next', 'done'], maxLoops: 500,
    configSchema: {
      mode: { type: 'string', title: '模式', enum: ['auto', 'link', 'click', 'url_param', 'scroll'], default: 'auto' },
      max_pages: { type: 'number', title: '最大页数', default: 10 },
      selector: { type: 'string', title: '下一页选择器' },
      param: { type: 'string', title: '页码参数' },
      stop_expression: { type: 'string', title: '停止表达式', placeholder: 'pages >= 5' },
    },
  },
  {
    type: 'data.split', label: '拆分文本条目', category: '数据', color: '#14b8a6', icon: '✂',
    description: '从参数/文本按正则提取多条记录（如批量 URL）', outputs: ['success', 'empty'],
    configSchema: {
      source: { type: 'string', title: '文本模板', placeholder: '{{params.urls}}' },
      field: { type: 'string', title: '写入字段', default: 'url' },
      pattern: { type: 'string', title: '匹配正则', default: 'https?://[^\\s,，;；]+' },
      copy_to: { type: 'array', title: '复制到其它字段' },
      limit: { type: 'number', title: '最多条数', default: 500 },
    },
  },
  {
    type: 'data.regex_list', label: '正则提取列表', category: '数据', color: '#14b8a6', icon: '🔣',
    description: '从文本字段中提取所有匹配 URL 写入列表字段', outputs: ['success'],
    configSchema: {
      source_field: { type: 'string', title: '源字段', default: 'content_html' },
      pattern: { type: 'string', title: '提取正则' },
      target_field: { type: 'string', title: '写入字段', default: 'media_urls' },
      limit: { type: 'number', title: '单条最多匹配数', default: 500 },
    },
  },
  {
    type: 'data.expand', label: '展开列表', category: '数据', color: '#14b8a6', icon: '⤢',
    description: '把记录里的列表/多值字段展开为多条记录', outputs: ['success', 'empty'],
    configSchema: {
      fields: { type: 'array', title: '展开字段', default: ['media_urls'] },
      target_field: { type: 'string', title: '写入字段', default: 'url' },
      keep_fields: { type: 'array', title: '保留字段（可选）' },
      split_pattern: { type: 'string', title: '字符串拆分正则（可选）' },
      filter_pattern: { type: 'string', title: '值过滤正则（可选）' },
      limit: { type: 'number', title: '最多展开条数', default: 2000 },
    },
  },
  {
    type: 'data.clean', label: '清洗规则', category: '数据', color: '#14b8a6', icon: '🧹',
    description: '去空格、正则替换、日期格式化、类型转换', outputs: ['success'],
    configSchema: {
      scope: { type: 'string', title: '作用域', enum: ['items', 'record'], default: 'items' },
      rules: { type: 'object', title: '字段规则' },
    },
  },
  {
    type: 'data.map', label: '字段映射', category: '数据', color: '#14b8a6', icon: '↔',
    description: '原始字段映射为业务标准字段', outputs: ['success'],
    configSchema: { mapping: { type: 'array', title: '映射规则' } },
  },
  {
    type: 'data.filter', label: '过滤', category: '数据', color: '#14b8a6', icon: '⏷',
    description: '按条件过滤记录', outputs: ['success'],
    configSchema: {
      field: { type: 'string', title: '字段' },
      op: { type: 'string', title: '操作符', enum: ['contains', 'equals', 'regex', 'not_empty', 'gt', 'lt'], default: 'contains' },
      value: { type: 'string', title: '值' },
    },
  },
  {
    type: 'data.dedupe', label: '去重', category: '数据', color: '#14b8a6', icon: '⧉',
    description: '按主键/唯一字段/内容哈希去重', outputs: ['success'],
    configSchema: { fields: { type: 'array', title: '唯一字段' } },
  },
  {
    type: 'data.diff', label: '查新增', category: '数据', color: '#0f766e', icon: '⊕',
    description: '按唯一字段和库里已有记录比对，只留这次新出现的', outputs: ['success', 'empty'],
    configSchema: { fields: { type: 'array', title: '比对字段', default: ['url'] } },
  },
  {
    type: 'data.validate', label: '数据校验', category: '数据', color: '#14b8a6', icon: '✓',
    description: '必填、类型、长度、正则规则', outputs: ['success', 'invalid'],
    configSchema: {
      schema: { type: 'array', title: '校验规则' },
      drop_invalid: { type: 'boolean', title: '丢弃无效数据', default: true },
    },
  },
  {
    type: 'data.store', label: '保存数据', category: '数据', color: '#0d9488', icon: '💾',
    description: '写入统一数据记录模型，支持增量与版本', outputs: ['success'],
    configSchema: {
      source: { type: 'string', title: '保存来源', placeholder: '留空沿用已提取记录' },
      fields: { type: 'array', title: '保存字段格式' },
      format: { type: 'object', title: '记录 JSON 模板' },
      filter: { type: 'object', title: '所选记录' },
      policy: { type: 'object', title: '数据策略', placeholder: '{"unique_fields":["link"]}' },
      clear: { type: 'boolean', title: '入库后清空内存', default: true },
    },
  },
  {
    type: 'logic.condition', label: '条件分支', category: '逻辑', color: '#f59e0b', icon: '⑂',
    description: '表达式为真走 true 分支', outputs: ['true', 'false'],
    configSchema: {
      expression: { type: 'string', title: '表达式', placeholder: 'len(items) > 0' },
    },
  },
  {
    type: 'logic.loop', label: '循环', category: '逻辑', color: '#f59e0b', icon: '⟳',
    description: '回到指定节点继续执行', outputs: ['loop', 'exit'], maxLoops: 100,
    configSchema: {
      max_loops: { type: 'number', title: '最大次数', default: 10 },
      stop_expression: { type: 'string', title: '停止条件' },
    },
  },
  {
    type: 'storage.upload', label: '上传到存储', category: '工具', color: '#0ea5e9', icon: '☁',
    description: '把本地图片/视频/文件上传到 FTP/SFTP/SMB/NFS，自动建目录，可删本地',
    outputs: ['success', 'empty', 'error'],
    configSchema: {
      protocol: { type: 'string', title: '协议', enum: ['ftp', 'sftp', 'smb', 'nfs'], default: 'sftp' },
      host: { type: 'string', title: '主机' },
      port: { type: 'number', title: '端口' },
      username: { type: 'string', title: '用户名' },
      password: { type: 'string', title: '密码' },
      share: { type: 'string', title: 'SMB 共享名' },
      export: { type: 'string', title: 'NFS 导出路径' },
      remote_dir: { type: 'string', title: '远端目录模板', default: '/upload/{{date}}' },
      filename: { type: 'string', title: '远端文件名模板（可选）' },
      path_field: { type: 'string', title: '本地路径字段（留空自动）' },
      limit: { type: 'number', title: '最多上传数', default: 50 },
      delete_after: { type: 'boolean', title: '上传后删本地', default: true },
    },
  },
  {
    type: 'media.hls', label: '视频下载(HLS)', category: '工具', color: '#8b5cf6', icon: '🎬',
    description: '解析视频页/m3u8，并发下载分片用 ffmpeg 合并成 mp4',
    outputs: ['success', 'empty', 'error'],
    configSchema: {
      url_field: { type: 'string', title: 'URL 字段', default: 'url' },
      subdir: { type: 'string', title: '保存子目录', default: 'videos' },
      limit: { type: 'number', title: '最多下载数', default: 1 },
      jobs: { type: 'number', title: '分片并发', default: 6 },
      filename: { type: 'string', title: '文件名模板' },
      force_ffmpeg: { type: 'boolean', title: '强制 ffmpeg 直抓', default: false },
    },
  },
  {
    type: 'flow.call_project', label: '调用任务', category: '流程', color: '#22c55e', icon: '🔁',
    description: '在流程里调用另一个项目的流程，可逐条调用并合并产出',
    outputs: ['success', 'empty', 'error'],
    configSchema: {
      project_id: { type: 'string', title: '目标项目 ID/名称' },
      params: { type: 'object', title: '参数' },
      foreach: { type: 'boolean', title: '逐条调用', default: false },
      merge: { type: 'boolean', title: '合并产出', default: true },
      limit: { type: 'number', title: '最多调用次数', default: 50 },
    },
  },
  {
    type: 'translate.text', label: '翻译为中文', category: '工具', color: '#14b8a6', icon: '🌐',
    description: '把标题/摘要等英文文本翻成中文（有道，免费）',
    outputs: ['success', 'empty'],
    configSchema: {
      fields: { type: 'string', title: '字段(逗号分隔)', default: 'title,summary' },
      suffix: { type: 'string', title: '译文后缀', default: '_zh' },
      engine: { type: 'string', title: '引擎', enum: ['youdao', 'google'], default: 'youdao' },
      limit: { type: 'number', title: '最多条数', default: 30 },
    },
  },
  {
    type: 'util.delay', label: '延时', category: '工具', color: '#64748b', icon: '⏱',
    description: '随机延时降低目标压力', outputs: ['success'],
    configSchema: {
      ms: { type: 'number', title: '毫秒', default: 1000 },
      jitter: { type: 'number', title: '随机抖动(ms)', default: 500 },
    },
  },
  {
    type: 'util.save_text', label: '保存文本文件', category: '工具', color: '#64748b', icon: '📄',
    description: '把模板渲染文本写入本地文件并记录路径（后续可上传）', outputs: ['success', 'error'],
    configSchema: {
      content: { type: 'string', title: '文本模板' },
      filename: { type: 'string', title: '文件名模板', default: '{{record.title}}.txt' },
      subdir: { type: 'string', title: '保存子目录', default: 'text' },
      path_field: { type: 'string', title: '写入路径字段', default: 'text_path' },
      max_chars: { type: 'number', title: '最大字符数', default: 1000000 },
    },
  },
  {
    type: 'util.log', label: '日志', category: '工具', color: '#64748b', icon: '📝',
    description: '输出调试日志', outputs: ['success'],
    configSchema: { message: { type: 'string', title: '内容' }, level: { type: 'string', title: '级别', enum: ['info', 'warn', 'error'], default: 'info' } },
  },
  {
    type: 'media.download', label: '下载媒体', category: '工具', color: '#0ea5e9', icon: '⬇️',
    description: '把图片/视频/音频下载到本地 artifacts', outputs: ['success', 'error'],
    configSchema: {
      url_field: { type: 'string', title: 'URL 字段名', default: 'media_url' },
      headers: { type: 'object', title: '请求头' },
      concurrency: { type: 'number', title: '普通文件并发下载数', default: 1 },
      hls_jobs: { type: 'number', title: 'HLS 分片并发数', default: 4 },
      subdir: { type: 'string', title: '子目录', default: 'media' },
      filename: { type: 'string', title: '文件名模板（可选）' },
      limit: { type: 'number', title: '单次上限', default: 20 },
    },
  },
  {
    type: 'media.ffmpeg', label: 'FFmpeg 处理', category: '工具', color: '#8b5cf6', icon: '🎬',
    description: '探测时长/分辨率、抽封面、转码', outputs: ['success', 'error'],
    configSchema: {
      path: { type: 'string', title: '文件路径', default: '{{record.local_path}}' },
      op: { type: 'string', title: '操作', enum: ['probe', 'thumbnail', 'transcode', 'hls'], default: 'probe' },
      at: { type: 'string', title: '抽帧时间(秒)', default: '1' },
      out: { type: 'string', title: '输出路径（可选）' },
      crf: { type: 'string', title: '转码 CRF', default: '28' },
    },
  },
  {
    type: 'search.keyword', label: '关键字搜索', category: '工具', color: '#f59e0b', icon: '🔍',
    description: '关键字套进搜索 URL，抓结果并翻页', outputs: ['success', 'empty', 'error'],
    configSchema: {
      url_template: { type: 'string', title: '搜索 URL 模板', help: '用 {kw} 和 {page} 占位' },
      keyword: { type: 'string', title: '关键字', default: '{{params.keyword}}' },
      pages: { type: 'number', title: '页数（0=全量）', default: 1 },
      container: { type: 'string', title: '结果容器选择器（可选）' },
      link_selector: { type: 'string', title: '链接选择器', default: 'a[href]' },
      href_contains: { type: 'string', title: 'URL 必须包含（可选）', help: '如 /video/ 只留结果链接' },
    },
  },
  {
    type: 'util.notify', label: '飞书通知', category: '工具', color: '#0ea5e9', icon: '🔔',
    description: '推送结果卡片到飞书机器人', outputs: ['success'],
    configSchema: {
      webhook: { type: 'string', title: 'Webhook（空=项目配置）' },
      status: { type: 'string', title: '状态', default: 'completed' },
    },
  },
  {
    type: 'util.feishu_digest', label: '飞书汇总', category: '工具', color: '#0ea5e9', icon: '📨',
    description: '把新增条目格式化成飞书卡片推送到机器人', outputs: ['success', 'empty'],
    configSchema: {
      webhook: { type: 'string', title: '飞书 Webhook' },
      secret: { type: 'string', title: '签名 Secret' },
      title: { type: 'string', title: '卡片标题' },
      item_format: { type: 'string', title: '每条格式' },
      limit: { type: 'number', title: '最多展示条数' },
    },
  },
  {
    type: 'util.ocr', label: 'OCR 识别', category: '工具', color: '#a855f7', icon: '👁',
    description: '识别验证码/图片文字（ddddocr / pyocrcaptcha）', outputs: ['success', 'error'],
    configSchema: {
      engine: { type: 'string', title: '引擎', enum: ['auto', 'ddddocr', 'pyocrcaptcha'], default: 'auto' },
      image_url: { type: 'string', title: '图片 URL' },
      selector: { type: 'string', title: '验证码元素选择器' },
      fill_selector: { type: 'string', title: '回填输入框选择器' },
    },
  },
  {
    type: 'util.login_check', label: '登录态检查', category: '工具', color: '#a855f7', icon: '🔑',
    description: '校验会话有效性，失效中断并告警', outputs: ['valid', 'invalid'],
    configSchema: { profile_id: { type: 'string', title: '登录态 ID（空=项目配置）' } },
  },
  {
    type: 'util.takeover', label: '人工接管', category: '工具', color: '#f97316', icon: '🙋',
    description: '遇到验证码/MFA 暂停等待人工处理', outputs: ['resumed', 'timeout'],
    configSchema: {
      reason: { type: 'string', title: '原因', enum: ['captcha', 'mfa', 'login'], default: 'captcha' },
      timeout: { type: 'number', title: '等待秒数', default: 300 },
    },
  },
  {
    type: 'plugin.python', label: 'Python 插件', category: '扩展', color: '#f43f5e', icon: '🧩',
    description: '加载本地插件模块实现特殊协议', outputs: ['success', 'error'],
    configSchema: {
      module: { type: 'string', title: '插件文件名', placeholder: 'my_parser.py' },
      args: { type: 'object', title: '参数' },
    },
  },
];

export const NODE_MAP: Record<string, NodeSpec> = Object.fromEntries(NODE_CATALOG.map((n) => [n.type, n]));

export const CATEGORY_ORDER = ['流程', '采集', '浏览器', '提取', '分页', '数据', '逻辑', '工具', '扩展'];

export const STATUS_STYLE: Record<string, { color: string; label: string }> = {
  error: { color: '#ef4444', label: '失败' },
  idle: { color: '#64748b', label: '空闲' },
  pending: { color: '#f59e0b', label: '等待' },
  running: { color: '#38bdf8', label: '运行中' },
  success: { color: '#10b981', label: '成功' },
  warning: { color: '#f59e0b', label: '告警' },
};
