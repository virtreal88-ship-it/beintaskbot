(() => {
  const languages = ['en', 'az', 'ru'];
  const labels = { en: 'English', az: 'Azərbaycan', ru: 'Русский' };
  const text = {
    en: {
      '.support-link':['Support'], '.language-menu summary':['English ▾'],
      '.login[data-copy="login"]':['Sign in'],
      '.eyebrow':['One workspace for your business'], 'h1':['From the first call to a sale. Support stays connected.'], '.lead':['Manage the customer journey from calls and chats through orders and sales. Keep technical support and cases in the same system, with AI agents helping your team use customer context and choose next steps.'],
      '.hero-actions .primary':['Start for free →'], '.dash-top span:first-child':['BeinOne · Today at a glance'], '.metric:nth-child(1) small':['New requests'], '.metric:nth-child(2) small':['Active tasks'],
      '.deal-card:nth-child(1) small':['Deal'], '.deal-card:nth-child(1) b':['Customer follow-up'], '.deal-card:nth-child(1) .tag':['In progress'], '.deal-card:nth-child(2) small':['Task'], '.deal-card:nth-child(2) b':['Today’s top priority'], '.deal-card:nth-child(2) .tag':['Today'],
      '#imkanlar .section-title span':['One platform'], '#imkanlar h2':['Every stage of your workflow, in view'], '#imkanlar .section-title p':['Your team’s essential tools work together, so information stays in one system.'],
      '#imkanlar .feature h3':['Deals','Tasks','Unified conversation history','AI replies and summaries','Kommo integration','Linear integration','Priority orders and balances','Roles and permissions','Smart notifications'],
      '#imkanlar .feature p':['Track every stage from a new request to a sale, with a clear owner and next step.','Create tasks, assign an owner and due date, and keep priorities and overdue work visible.','View conversations from available connected sources, including photos, video, and voice messages.','AI drafts replies for a manager to review and summarizes conversations and voice messages. Turn a summary into a task or note in one click.','Sync Kommo customers, leads, stages, tasks, and notes with your workflow — without making staff learn another CRM.','Give directors a focused approval list for selected Linear tasks. Approve, send back for discussion, or open them in Linear.','Post an order for the team: the first available colleague can accept it. Confirm the amount after the work and track the pending balance.','Each user sees only the sections and information they need. Administrators can manage the whole workflow.','Send new requests, tasks, and important updates to the right colleague so no lead is missed.'],
      '.workflow .section-kicker':['The whole business workflow'], '.workflow h2':['From customer conversations to work completed'], '.workflow > div:first-child p':['BeinOne connects customer communication, CRM records, sales, team execution, and financial oversight in one workspace.'], '.step-kind':['Customer','Sales','Team','Results'], '.step b':['Channels and customer profile','CRM and sales pipeline','Tasks and team ownership','Execution and oversight'], '.step > span':['Messages from WhatsApp, TikTok and website chat, with the customer’s contact details and context.','Link companies and contacts to deals, and follow each stage and next step.','Assign work to colleagues, manage role-based access and keep priorities visible.','Track approvals and financial outcomes, receive notifications, and review AI drafts and summaries.'], '.flow-tools span':['Conversations','Sales pipeline','Tasks','Priority orders','Finance','AI assistance','Notifications'],
      '#istifadeci .section-title span':['For every role'], '#istifadeci h2':['Give every teammate a workspace that fits'], '#istifadeci .section-title p':['The interface adapts to each person’s role, without clutter or unnecessary information.'], '.role b':['Administrator','Sales and office team','Field team'], '.role p':['Manages colleagues, permissions, workflows, orders, and overall results.','Works with their customers, tasks, conversations, and daily priorities.','Accepts available orders and tracks progress and their own work balance.'],
      '.cta h2':['Run your business with clarity.'], '.cta > p:first-of-type':['BeinOne helps sales, service, and operations teams organize their daily work.'], '.cta .primary':['Set up your company →'], '.cta .text-link':['Discover BeinOne Connect for WhatsApp channels →']
    },
    ru: {
      '.support-link':['Поддержка'], '.language-menu summary':['Русский ▾'],
      '.login[data-copy="login"]':['Войти'],
      '.eyebrow':['Единая рабочая система для бизнеса'], 'h1':['От первого звонка до продажи. Поддержка — в той же системе.'], '.lead':['Ведите путь клиента от звонков и чатов до заказа и продажи. Управляйте технической поддержкой и обращениями в той же системе; ИИ-агенты помогают команде учитывать контекст клиента и выбирать следующие шаги.'],
      '.hero-actions .primary':['Начать бесплатно →'], '.dash-top span:first-child':['BeinOne · Обзор на сегодня'], '.metric:nth-child(1) small':['Новые обращения'], '.metric:nth-child(2) small':['Активные задачи'],
      '.deal-card:nth-child(1) small':['Сделка'], '.deal-card:nth-child(1) b':['Связаться с клиентом'], '.deal-card:nth-child(1) .tag':['В работе'], '.deal-card:nth-child(2) small':['Задача'], '.deal-card:nth-child(2) b':['Главный приоритет дня'], '.deal-card:nth-child(2) .tag':['Сегодня'],
      '#imkanlar .section-title span':['Одна платформа'], '#imkanlar h2':['Все этапы рабочего процесса под контролем'], '#imkanlar .section-title p':['Основные инструменты команды работают вместе, а данные остаются в одной системе.'],
      '#imkanlar .feature h3':['Сделки','Задачи','Единая история общения','Ответы и сводки ИИ','Интеграция с Kommo','Интеграция с Linear','Срочные заказы и баланс','Роли и права доступа','Умные уведомления'],
      '#imkanlar .feature p':['Отслеживайте путь от обращения до продажи, ответственного и следующего шага.','Создавайте задачи, назначайте исполнителя и срок. Приоритеты и просрочки всегда на виду.','Просматривайте диалоги из доступных подключённых источников, включая фото, видео и голосовые сообщения.','ИИ подготовит черновик ответа для менеджера и кратко изложит переписку и голосовые сообщения. Создайте задачу или заметку по сводке в один клик.','Клиенты, лиды, этапы, задачи и заметки из Kommo синхронизируются с вашим процессом — сотрудникам не нужно осваивать ещё одну CRM.','Руководитель видит отдельный список выбранных задач Linear на подтверждение. Подтвердите, верните на обсуждение или откройте задачу в Linear.','Опубликуйте заказ для команды: его примет первый свободный сотрудник. Подтвердите сумму после выполнения и отслеживайте ожидающий баланс.','Каждый пользователь видит только нужные ему разделы и данные. Администратор управляет всем процессом.','Новые обращения, задачи и важные изменения приходят нужным сотрудникам — ни один лид не потеряется.'],
      '.workflow .section-kicker':['Все процессы компании'], '.workflow h2':['От общения с клиентом до выполненной работы'], '.workflow > div:first-child p':['BeinOne связывает общение с клиентами, CRM, продажи, работу команды и финансовый контроль в одном пространстве.'], '.step-kind':['Клиенты','Продажи','Команда','Результат'], '.step b':['Каналы и карточка клиента','CRM и этапы продаж','Задачи и ответственность','Выполнение и контроль'], '.step > span':['Сообщения из WhatsApp, TikTok и чата сайта, контактные данные и контекст клиента.','Связывайте компании и контакты со сделками, следите за этапами и следующим шагом.','Назначайте задачи сотрудникам и управляйте их доступом по ролям.','Следите за согласованиями и финансовыми результатами, получайте уведомления, проверяйте черновики и сводки ИИ.'], '.flow-tools span':['Диалоги','Воронка продаж','Задачи','Срочные заказы','Финансы','ИИ-помощь','Уведомления'],
      '#istifadeci .section-title span':['Для каждой роли'], '#istifadeci h2':['Каждому сотруднику — своё рабочее пространство'], '#istifadeci .section-title p':['Интерфейс учитывает роль пользователя — без сложных меню и лишних данных.'], '.role b':['Администратор','Продажи и офис','Исполнитель'], '.role p':['Управляет сотрудниками, правами, процессами, заказами и общими результатами.','Работает со своими клиентами, задачами, переписками и ежедневными приоритетами.','Принимает доступные заказы, отслеживает выполнение и свой рабочий баланс.'],
      '.cta h2':['Управляйте бизнесом понятнее.'], '.cta > p:first-of-type':['BeinOne помогает командам продаж, сервиса и операций организовать ежедневную работу.'], '.cta .primary':['Настроить компанию →'], '.cta .text-link':['Узнайте о BeinOne Connect для каналов WhatsApp →']
    }
  };
  const selectors = Object.keys(text.en);
  const originals = new Map(selectors.map(selector => [selector, Array.from(document.querySelectorAll(selector), node => node.querySelector('span') ? node.firstChild.nodeValue : node.textContent)]));
  function apply(language, save = true) {
    if (!languages.includes(language)) language = 'en';
    document.documentElement.lang = language;
    document.querySelectorAll('[data-site-language]').forEach(link => {
      link.setAttribute('aria-current', String(link.dataset.siteLanguage === language));
      link.href = `/?site_lang=${link.dataset.siteLanguage}`;
    });
    document.querySelectorAll('[data-public-page]').forEach(link => {
      const page = link.dataset.publicPage;
      link.href = '/' + page + '?lang=' + language;
    });
    const dict = language === 'az' ? null : text[language];
    selectors.forEach(selector => {
      document.querySelectorAll(selector).forEach((node, i) => {
        const value = dict ? dict[selector]?.[i] : originals.get(selector)?.[i];
        if (value === undefined) return;
        if (node.querySelector('span')) {
          const textNode = Array.from(node.childNodes).find(child => child.nodeType === Node.TEXT_NODE && child.nodeValue.trim());
          if (textNode) textNode.nodeValue = ` ${value.replace(/\s*→\s*$/, '')} `;
        }
        else node.textContent = value;
      });
    });
    const summary = document.querySelector('.language-menu summary');
    summary.querySelector('.language-current').textContent = labels[language];
    summary.setAttribute('aria-label', ({en:'Choose language',az:'Dil seçin',ru:'Выбрать язык'})[language] + ': ' + labels[language]);
    document.querySelector('meta[name="description"]').content = ({en:'From the first customer call or chat through orders, sales and support, BeinOne keeps the whole customer journey in one system with AI agents helping the team.',az:'BeinOne ilk zəng və ya çatdan sifariş və satışa, daha sonra texniki dəstək və müraciətlərə qədər bütün müştəri yolunu vahid sistemdə birləşdirir; AI agentləri komandaya kömək edir.',ru:'BeinOne объединяет путь клиента от первого звонка или чата до заказа, продажи и последующей поддержки; ИИ-агенты помогают команде работать с контекстом.'})[language];
    if (save) {
      localStorage.setItem('crm.site.language', language);
      document.cookie = `site_language=${language}; Max-Age=31536000; Path=/; SameSite=Lax; Secure`;
    }
  }
  const params = new URLSearchParams(location.search);
  const allowedUrlLanguage = params.get('site_lang') || params.get('lang');
  let initial = allowedUrlLanguage || localStorage.getItem('crm.site.language') || 'en';
  if (!languages.includes(initial)) initial = 'en';
  apply(initial, Boolean(allowedUrlLanguage));
  document.querySelectorAll('[data-site-language]').forEach(link => link.addEventListener('click', event => {
    event.preventDefault(); apply(link.dataset.siteLanguage); document.querySelector('.language-menu').open = false;
    history.replaceState(null, '', `/?site_lang=${link.dataset.siteLanguage}`);
  }));
  document.addEventListener('click', event => { if (!event.target.closest('.language-menu')) document.querySelector('.language-menu').open = false; });
  document.querySelectorAll('.mobile-nav-panel a').forEach(link => link.addEventListener('click', () => { document.querySelector('.mobile-nav').open = false; }));
  const header = document.querySelector('.nav');
  const updateHeader = event => {
    const scrollTop = Math.max(
      window.scrollY || 0,
      document.scrollingElement?.scrollTop || 0,
      event?.target?.scrollTop || 0
    );
    header.classList.toggle('is-scrolled', scrollTop > 24);
  };
  window.addEventListener('scroll', updateHeader, { passive: true });
  document.addEventListener('scroll', updateHeader, { passive: true, capture: true });
  window.addEventListener('pageshow', updateHeader);
  updateHeader();
})();

