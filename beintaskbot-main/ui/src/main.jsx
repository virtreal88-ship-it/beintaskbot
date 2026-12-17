import '../../docs/tenant-native-deal-outcome.js';
import QRCode from 'qrcode';
window.tenantRenderPairingQR = text => QRCode.toDataURL(text, {width:320, margin:2, errorCorrectionLevel:'M'});
import {useDealCardActivation} from './deal-card-activation.js';
import { moveKommoDeal, verifyKommoDealMove, hasPendingKommoDealMove, canIdentifyKommoDeal } from "./kommo-deal-move.js";
window.tenantKommoStageMove = { move: moveKommoDeal, canIdentify: canIdentifyKommoDeal };
import { NativeDealBoard, dealProfileScope } from "./native-deal-board.jsx";
import { CompanyPriorityBadge } from "./company-priority-badge";
import React, { useEffect, useMemo, useRef, useState } from "react";
import {useDealBulkSelection} from "./deal-bulk-selection.jsx";
import { createRoot } from "react-dom/client";
import { createPortal } from "react-dom";
import "./app-shell.js";
import {taskColumns, taskBoardLabels} from "./task-columns.js";
import {cardDragFootprint, kanbanDropColumn} from "./kanban-drop.js";
import {dealColumns,visibleDealColumns,dealDropStage,dealSettingsGroups} from "./deal-columns.js";
import {stageStyle} from "./deal-stage-style.js";
import {DealStageBadge, DealStageSelect} from "./deal-stage-badge.jsx";
import {BoardPipelineTools, SystemFinalStageRow, useBoardColumnTools} from "./board-column-tools.jsx";
import { AIDashboard } from "./ai-dashboard.jsx";
import { WhatsAppIntegration } from "./whatsapp-integration.jsx";
import { InstagramConnection } from "./instagram-connection.jsx";
import {
  Badge,
  Box,
  Button,
  Card,
  ChakraProvider,
  Checkbox,
  Dialog,
  Flex,
  Grid,
  Heading,
  Input,
  Portal,
  Spinner,
  Stack,
  Table,
  Text,
  createSystem,
  defaultConfig,
  defineConfig,
} from "@chakra-ui/react";

const brandConfig = defineConfig({
  theme: {
    tokens: {
      colors: {
        brand: {
          50: { value: "var(--app-accent-soft)" },
          100: { value: "var(--app-accent-soft)" },
          500: { value: "#0284c7" },
          600: { value: "#0369a1" },
          700: { value: "var(--app-accent)" },
          900: { value: "var(--app-ink)" },
        },
        app: {
          surface: { value: "var(--app-surface)" },
          raised: { value: "var(--app-raised)" },
          ink: { value: "var(--app-ink)" },
          muted: { value: "var(--app-muted)" },
          line: { value: "var(--app-line)" },
          accent: { value: "var(--app-accent)" },
        },
      },
      fonts: { body: { value: "Inter, ui-sans-serif, system-ui, sans-serif" } },
      radii: { crm: { value: "12px" } },
      shadows: { crm: { value: "0 1px 2px rgba(0,0,0,.05)" } },
    },
    semanticTokens: {
      colors: {
        bg: {
          DEFAULT: { value: "{colors.app.surface}" },
          subtle: { value: "{colors.app.raised}" },
          muted: { value: "{colors.app.raised}" },
          panel: { value: "{colors.app.surface}" },
        },
        fg: {
          DEFAULT: { value: "{colors.app.ink}" },
          muted: { value: "{colors.app.muted}" },
          subtle: { value: "{colors.app.muted}" },
        },
        border: {
          DEFAULT: { value: "{colors.app.line}" },
          muted: { value: "{colors.app.line}" },
          subtle: { value: "{colors.app.line}" },
        },
        brand: {
          solid: { value: "#0284c7" },
          contrast: { value: "#fff" },
          fg: { value: "{colors.app.accent}" },
          subtle: { value: "{colors.brand.50}" },
          muted: { value: "{colors.brand.100}" },
          emphasized: { value: "{colors.app.accent}" },
          focusRing: { value: "{colors.app.accent}" },
        },
        gray: {
          fg: { value: "{colors.app.ink}" },
          solid: { value: "{colors.app.ink}" },
          contrast: { value: "{colors.app.surface}" },
          subtle: { value: "{colors.app.raised}" },
          muted: { value: "{colors.app.raised}" },
          emphasized: { value: "{colors.app.line}" },
        },
      },
    },
  },
});
const system = createSystem(defaultConfig, brandConfig);
const roots = new Map();
const roles = {
  owner: "Şirkət sahibi",
  admin: "Administrator",
  manager: "Menecer",
  operator: "Operator",
  worker: "Operator",
  master: "Usta",
};
const permissionLabelsBase = {
  night_report: "Gecə növbəsi hesabatı",
  dialogs: "Диалоги",
  support: "Обращения",
  deals: "Sövdələşmələr",
  tasks: "Tapşırıqlar",
  customers: "Müştərilər",
  hot_orders: "İsti sifarişlər",
  finance: "Maliyyə",
  linear: "Linear",
  settings: "Tənzimləmələr",
  employees: "Əməkdaşlar",
  integrations: "İnteqrasiyalar",
  ai_agents: "AI agentləri",
};
const permissionLabels = {
  ...permissionLabelsBase,
  ...Object.fromEntries(
    Object.entries(permissionLabelsBase).flatMap(([key, label]) => [
      [`${key}:view`, `Baxış · ${label}`],
      [`${key}:create`, `Yaratmaq · ${label}`],
      [`${key}:update`, `Dəyişmək · ${label}`],
      [`${key}:delete`, `Silmək · ${label}`],
      [`${key}:assign`, `Təyin etmək · ${label}`],
      [`${key}:manage`, `İdarə etmək · ${label}`],
    ]),
  ),
};
const moizvonkiCardCopy = {
  ru: {ready:"Настроено", details:"Подробнее", body:"Звонки автоматически сохраняются в карточке клиента и попадают в диалог сотрудника, когда он связан с клиентом. Запись клиенту не отправляется.", mode:"Подключение управляется на сервере. Эта карточка не изменяет настройки."},
  az: {ready:"Quraşdırılıb", details:"Ətraflı", body:"Zənglər avtomatik olaraq müştəri kartında saxlanılır və əlaqəli əməkdaş dialoqunda görünür. Yazı müştəriyə göndərilmir.", mode:"Bağlantı serverdə idarə olunur. Bu kart ayarları dəyişmir."},
  en: {ready:"Configured", details:"Details", body:"Calls are saved to the customer card and appear in the staff member’s linked conversation. Recordings are not sent to customers.", mode:"This connection is managed on the server. This card does not change settings."},
};
const integrationCatalog = [
  {
    id: "moizvonki", name: "Мои Звонки", mark: "MZ", color: "#248572",
    copy: {
      ru: {category:"Телефония", description:"История звонков и записи в BeinOne."},
      az: {category:"Telefoniya", description:"BeinOne-da zəng tarixçəsi və səs yazıları."},
      en: {category:"Telephony", description:"Call history and recordings in BeinOne."},
    },
  },
  {
    id: "instagram", name: "Instagram", mark: "IG", color: "#a43d72",
    copy: {
      ru: {category:"Каналы сообщений", description:"Подключение аккаунта Instagram Direct."},
      az: {category:"Mesaj kanalları", description:"Instagram Direct hesabının qoşulması."},
      en: {category:"Messaging channels", description:"Connect an Instagram Direct account."},
    },
  },
  {
    id: "tiktok", name: "TikTok", mark: "TT", color: "#309a99",
    copy: {
      ru: {category:"Каналы сообщений", description:"Переписка в разделе «Диалоги»."},
      az: {category:"Mesaj kanalları", description:"Dialoqlarda TikTok mesajları."},
      en: {category:"Messaging channels", description:"TikTok messages in Dialogs."},
    },
  },
  {
    id: "kommo",
    name: "Kommo",
    mark: "K",
    color: "#635BFF",
    action: "setup",
    features: ["Sövdələşmə və mərhələlər", "Tapşırıqlar", "Mesaj kanalları"],
    copy: {
      ru: {
        category: "CRM",
        description: "Синхронизация сделок, клиентов, задач и переписок.",
      },
      az: {
        category: "CRM",
        description:
          "Sövdələşmə, müştəri, tapşırıq və yazışmaların sinxronizasiyası.",
      },
      en: {
        category: "CRM",
        description: "Sync deals, customers, tasks and conversations.",
      },
    },
  },
  {
    id: "linear",
    name: "Linear",
    mark: "L",
    color: "#5E6AD2",
    section: "integrations",
    copy: {
      ru: {
        category: "Управление работой",
        description: "Задачи продукта, согласования и релизы.",
      },
      az: {
        category: "İşin idarə edilməsi",
        description: "Məhsul tapşırıqları, təsdiqlər və buraxılışlar.",
      },
      en: {
        category: "Work management",
        description: "Product tasks, approvals and releases.",
      },
    },
  },
  {
    id: "openai",
    name: "OpenAI",
    mark: "AI",
    color: "#111827",
    section: "ai",
    copy: {
      ru: {
        category: "Искусственный интеллект",
        description: "AI-функции компании с сохранёнными настройками.",
      },
      az: {
        category: "Süni intellekt",
        description: "Şirkətin saxlanmış parametrlərlə AI funksiyaları.",
      },
      en: {
        category: "Artificial intelligence",
        description: "Company AI features using saved settings.",
      },
    },
  },
  {
    id: "telegram",
    name: "Telegram",
    mark: "T",
    color: "#229ED9",
    section: "notifications",
    copy: {
      ru: {
        category: "Связь",
        description: "Вход сотрудников, уведомления и публикации.",
      },
      az: {
        category: "Rabitə",
        description: "Əməkdaş girişi, bildirişlər və paylaşımlar.",
      },
      en: {
        category: "Communication",
        description: "Employee access, notifications and announcements.",
      },
    },
  },
  {
    id: "whatsapp",
    name: "Ватсапп",
    mark: "WA", color: "#25D366", section: "whatsapp",
    copy: {
      ru: {category: "Каналы сообщений", description: "Переписка и звонки. Один QR для каждого номера."},
      az: {category: "Mesaj kanalları", description: "Mesajlar və zənglər. Hər nömrə üçün bir QR."},
      en: {category: "Messaging channels", description: "Messages and calls. One QR per number."},
    },
  },
  {
    id: "connect",
    name: "WhatsApp Connect",
    mark: "WA",
    color: "#25D366",
    section: "connect",
    copy: {
      ru: {
        category: "Каналы сообщений",
        description: "Резервная интеграция. Номера, которые ещё работают через Connect.",
      },
      az: {
        category: "Mesaj kanalları",
        description: "Ehtiyat inteqrasiya. Connect ilə işləyən nömrələr.",
      },
      en: {
        category: "Messaging channels",
        description: "Reserve integration for numbers still using Connect.",
      },
    },
  },
  {
    id: "beinsystems",
    name: "BeinSystems ERP",
    mark: "B",
    color: "#0A926E",
    features: [
      "Sövdələşmə və müştərilər",
      "Tapşırıqlar",
      "Vərəq və mərhələlər",
    ],
    copy: {
      ru: {
        category: "CRM / ERP",
        description: "Сделки, клиенты, задачи и этапы BeinSystems.",
      },
      az: {
        category: "CRM / ERP",
        description:
          "BeinSystems sövdələşmələri, müştərilər, tapşırıqlar və mərhələlər.",
      },
      en: {
        category: "CRM / ERP",
        description: "BeinSystems deals, customers, tasks and stages.",
      },
    },
  },
  {
    id: "beinsystems_operator",
    name: "BeinSystems Operator",
    mark: "O",
    color: "#155E75",
    privateProvider: true,
    section: "integrations",
    copy: {
      ru: {
        category: "Поддержка BeinSystems",
        description: "Приватный доступ к Operator для рабочего пространства BeinSystems.",
      },
      az: {
        category: "BeinSystems dəstəyi",
        description: "BeinSystems iş sahəsi üçün Operator-a məxfi giriş.",
      },
      en: {
        category: "BeinSystems support",
        description: "Private Operator access for the BeinSystems workspace.",
      },
    },
  },
];

function mount(id, node) {
  const host = document.getElementById(id);
  if (!host) return false;
  host.classList.remove("table");
  if (!roots.has(id)) roots.set(id, createRoot(host));
  roots.get(id).render(<ChakraProvider value={system}>{node}</ChakraProvider>);
  return true;
}
const formatDate = (value) => {
  if (!value) return "Tarix yoxdur";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Tarix yoxdur"
    : date
        .toLocaleString("en-GB", {
          day: "2-digit",
          month: "2-digit",
          year: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        })
        .replace(",", "");
};
const api = async (url, options = {}) => {
  const response = await fetch(url, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const result = await response
    .json()
    .catch(() => ({ success: false, error: "Server cavabı oxunmadı." }));
  if (!response.ok || !result.success)
    throw new Error(result.error || "Sorğu alınmadı.");
  return result;
};

function Empty({ children }) {
  return (
    <Box
      py="14"
      px="5"
      textAlign="center"
      color="app.muted"
      bg="app.surface"
      borderWidth="1px"
      borderColor="app.line"
      borderRadius="xl"
    >
      {children}
    </Box>
  );
}
function StatusBadge({ children, tone = "green" }) {
  return (
    <Badge
      colorPalette={tone}
      variant="subtle"
      borderRadius="full"
      px="2.5"
      py="1"
      fontWeight="700"
    >
      {children}
    </Badge>
  );
}
function IntegrationLogo({ provider, size = "md" }) {
  const item = integrationCatalog.find((row) => row.id === provider) || {};
  const boxSize = size === "lg" ? "64px" : size === "sm" ? "40px" : "52px";
  const iconSize = size === "lg" ? 30 : size === "sm" ? 20 : 25;
  const common = {
    width: iconSize,
    height: iconSize,
    viewBox: "0 0 24 24",
    fill: "none",
    xmlns: "http://www.w3.org/2000/svg",
  };
  let logo = null;
  if (provider === "telegram")
    logo = (
      <svg {...common}>
        <path
          d="M21.4 3.4 18.2 19c-.24 1.1-.88 1.37-1.78.85l-4.9-3.61-2.36 2.27c-.26.26-.48.48-.98.48l.35-5 9.1-8.23c.4-.35-.08-.55-.61-.2L5.78 12.64.94 11.13c-1.05-.33-1.07-1.05.22-1.56L20.08 2.3c.88-.32 1.65.2 1.32 1.1Z"
          fill="currentColor"
        />
      </svg>
    );
  else if (provider === "linear")
    logo = (
      <svg {...common}>
        <path
          d="M4.3 4.3a10.9 10.9 0 0 0-1.9 2.75l14.55 14.54a10.9 10.9 0 0 0 2.75-1.89L4.3 4.3Zm-2.65 4.8a11 11 0 0 0-.5 3.33l10.42 10.42a11 11 0 0 0 3.33-.5L1.65 9.1Zm-.23 6.38a11.02 11.02 0 0 0 7.1 7.1l-7.1-7.1ZM6.35 2.65l15 15a11 11 0 0 0-15-15Z"
          fill="currentColor"
        />
      </svg>
    );
  else if (provider === "openai")
    logo = (
      <svg {...common} viewBox="0 0 32 32">
        <path
          d="M15.9 3.8a7 7 0 0 1 11 5.8 7 7 0 0 1 1 12.3 7 7 0 0 1-11 5.8 7 7 0 0 1-11-5.8 7 7 0 0 1-1-12.3 7 7 0 0 1 11-5.8Zm0 4-5.8 3.4v6.7l5.8 3.4 5.8-3.4v-6.7l-5.8-3.4Zm0 3.2 3 1.8v3.5l-3 1.8-3-1.8v-3.5l3-1.8Z"
          fill="currentColor"
        />
      </svg>
    );
  else if (provider === "connect" || provider === "whatsapp")
    logo = (
      <svg {...common}>
        <path
          d="M20.2 11.8a8.2 8.2 0 0 1-12.1 7.2L3 20l1.1-4.8A8.2 8.2 0 1 1 20.2 11.8Z"
          stroke="currentColor"
          strokeWidth="1.8"
        />
        <path
          d="M8.7 8.4c.4-.6.9-.5 1.2-.1l.8 1.4c.2.3.1.6-.2.9l-.5.5c.6 1.1 1.4 1.9 2.5 2.4l.5-.6c.2-.3.6-.4.9-.2l1.4.7c.4.2.5.8.1 1.2-.5.6-1.2.9-2 .8-2.7-.5-5.6-3.3-5.9-5.8-.1-.5.3-1 .7-1.2Z"
          fill="currentColor"
        />
      </svg>
    );
  else if (provider === "kommo")
    logo = (
      <Text
        as="span"
        fontSize={size === "lg" ? "lg" : "md"}
        fontWeight="900"
        letterSpacing="-.8px"
        color="inherit"
      >
        kommo
      </Text>
    );
  else
    logo = (
      <Text
        as="span"
        fontSize={size === "lg" ? "lg" : "md"}
        fontWeight="900"
        letterSpacing="-.5px"
        color="inherit"
      >
        {provider === "tiktok" ? "TT" : provider === "instagram" ? "IG" : "BEIN"}
      </Text>
    );
  return (
    <Flex
      data-integration-logo={provider}
      w={boxSize}
      h={boxSize}
      flex="none"
      borderRadius="14px"
      bg={`${item.color}12`}
      color={item.color}
      borderWidth="1px"
      borderColor={`${item.color}26`}
      align="center"
      justify="center"
    >
      {logo}
    </Flex>
  );
}
const taskSourceOf = (task, settings) => settings.source === 'all' ? task?.source : settings.source;
const taskKeyOf = (task, settings) => {
  const id=String(task.id || task.kommo_task_id);
  return settings.source === 'all' ? taskSourceOf(task,settings)+':'+id : id;
};

function TasksTable({ rows = [], settings = {}, hideCompletion = false }) {
  const labels = settings.labels || {open:'Açıq',completed:'Tamamlandı',view:'Aç',complete:'Tamamla',deal:'Sövdələşmə',status:'Vəziyyət',due:'Son tarix',text:'Tapşırıq',none:'Göstərilməyib'};
  const dragged = useRef(false);
  if (!rows.length) return <Empty>{settings.empty || 'Açıq tapşırıq yoxdur.'}</Empty>;
  return <Card.Root borderColor="app.line" borderRadius="xl" overflow="hidden" shadow="xs">
    <Flex direction="column" divideY="1px" borderColor="app.line">
      {rows.map(task => {
        const id = String(task.id || task.kommo_task_id), status = task.status || (task.completed ? 'completed' : 'open');
        const source = taskSourceOf(task,settings), native = source === 'native';
        const taskText=value=>String(value??'').replace(/\n?\[CRM:[a-f0-9]{32}\]/g,'').trim();
        const generic=value=>['task','задача','tapşırıq'].includes(value.toLowerCase());
        const description=[task.text,task.description].map(taskText).find(value=>value&&!generic(value))||taskText(task.text||task.description);
        const plainTitle=taskText(task.display_title||description);
        const title=(generic(plainTitle)&&description&&!generic(description)||hideCompletion&&native&&plainTitle===description)?'':plainTitle;
        const clientName=String(task.customer_name??task.contact_name??'').trim();
        const clientPhone=String(task.customer_phone??task.phone??'').trim();
        const due=Date.parse(task.due_at||'');
        const overdue=status==='open'&&task.completed!==true&&Number.isFinite(due)&&due<Date.now();
        const priorityLabel = settings.priorityLabel?.(task);
        const priorityBadge = priorityLabel && (
          <span className="task-priority-badge" data-task-priority={task.priority}>{priorityLabel}</span>
        );
        const deadline=<Text as="span" data-task-feed-deadline="" data-task-feed-overdue={overdue?'':undefined} fontSize="xs"
          color={overdue?'fg.error':'app.muted'} style={overdue?{color:'var(--app-task-overdue,#c73737)'}:undefined} minW="0" overflowWrap="anywhere">
          {labels.due}: {task.due_at ? formatDate(task.due_at) : labels.none}
        </Text>;
        return <Flex key={taskKeyOf(task,settings)} data-task-open-surface={id} data-task-feed-source={source} role={settings.onOpen ? "group" : undefined} tabIndex={settings.onOpen ? 0 : undefined} aria-label={title||description||labels.text} cursor={settings.onOpen ? "pointer" : undefined}
          onDragStartCapture={()=>{dragged.current=true;}} onDragEndCapture={()=>{setTimeout(()=>{dragged.current=false;},0);}}
          onClick={event=>{if(!settings.onOpen || dragged.current || event.defaultPrevented || event.target.closest('button,a,input,select,textarea,label,[role="button"]'))return;settings.onOpen(id,task);}}
          onKeyDown={event=>{if(event.target===event.currentTarget && settings.onOpen && ['Enter',' '].includes(event.key)){event.preventDefault();settings.onOpen(id,task);}}}
          p="4" gap={hideCompletion?"2":"3"} justify="space-between" wrap="wrap" align="start">
          <Box data-task-card-heading={hideCompletion?"":undefined} flex="1" minW="0" display="flex" flexDirection="column" alignItems="flex-start">
            {title&&(settings.onOpen ? <Button variant="plain" h="auto" minH={hideCompletion?"0":"44px"} p="0" maxW="100%" whiteSpace="normal" textAlign="start" justifyContent="start" data-task-flow-open={id} onClick={event => {event.stopPropagation();settings.onOpen(id,task);}}>
              <Text data-task-title="" fontWeight="400" color="app.ink" overflowWrap="anywhere">{title}</Text>
            </Button> : <Text data-task-title="" fontWeight="400" color="app.ink">{title}</Text>)}
            {(clientName||clientPhone)&&<Box data-task-client="" minW="0">
              {clientName&&<Text as="span" display="block" m="0" lineHeight="1.4" data-card-client-name="" fontSize="sm" fontWeight="600" color="app.ink" overflowWrap="anywhere">{clientName}</Text>}
              {clientPhone&&clientPhone!==clientName&&<Text as="span" display="block" m="0" mt="1px" lineHeight="1.4" data-card-client-phone="" fontSize="xs" color="app.muted" fontVariantNumeric="tabular-nums" overflowWrap="anywhere">{clientPhone}</Text>}
            </Box>}
            <CompanyPriorityBadge companies={task.new_companies}/>
            {task.company_name && <Text data-task-company-name="" className="task-feed-company" fontSize="sm" color="app.ink">{task.company_name}</Text>}
            {task.responsible_name && <Text fontSize="sm" color="app.muted">{task.responsible_name}</Text>}
            {!hideCompletion&&deadline}
          </Box>
          {(!hideCompletion||settings.pendingMove?.(task))&&<Flex gap="2" wrap="wrap" align="center">
            {!hideCompletion&&priorityBadge}
            {!hideCompletion&&<StatusBadge tone={status === 'completed' ? 'gray' : 'green'}>{labels[status]}</StatusBadge>}
            {settings.pendingMove?.(task) && <Button minH="44px" variant="outline" onClick={event=>{event.stopPropagation();settings.onCheckMove?.(id,task);}}>{labels.check || 'Check original request'}</Button>}
            {!hideCompletion && !native && status === 'open' && (settings.canComplete ? settings.canComplete(task) === true : settings.complete !== false) && (settings.completionId ? settings.completionId(id)!==null : Number.isSafeInteger(Number(id))) && <Button minH="44px" colorPalette="brand" variant="outline" data-task-complete={id}>{labels.complete}</Button>}
            {!native && status === 'open' && !(settings.completionId ? settings.completionId(id)!==null : Number.isSafeInteger(Number(id))) && <Text fontSize="sm">{labels.unsafeComplete}</Text>}
          </Flex>}
          {description&&(native?hideCompletion||!title:description!==title)&&(!title&&settings.onOpen ?
            <Button data-task-flow-open={id} variant="plain" h="auto" minH={hideCompletion?"0":"44px"} p="0" w="100%" whiteSpace="normal" textAlign="start" justifyContent="start" onClick={event=>{event.stopPropagation();settings.onOpen(id,task);}}>
              <Text as="span" data-task-description="" w="100%" fontSize="sm" fontWeight="400" color="app.ink" whiteSpace="pre-wrap" overflowWrap="anywhere">{description}</Text>
            </Button> : <Text data-task-description="" w="100%" fontSize="sm" fontWeight="400" color="app.ink" whiteSpace="pre-wrap" overflowWrap="anywhere">{description}</Text>)}
          {hideCompletion&&<Flex data-task-card-footer="" w="100%" justify="space-between" align="center" gap="2" wrap="wrap">{deadline}{priorityBadge}</Flex>}
        </Flex>;
      })}
    </Flex>
  </Card.Root>;
}

function BoardControlIcon({ kind }) {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {kind === 'settings' ? <><path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="var(--chakra-colors-app-surface)"/><circle cx="15" cy="17" r="3" fill="var(--chakra-colors-app-surface)"/></> : kind === 'table' ? <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M9 4v16"/></> : <><rect x="3" y="4" width="5" height="13" rx="1"/><rect x="10" y="4" width="5" height="9" rx="1"/><rect x="17" y="4" width="4" height="16" rx="1"/></>}
  </svg>;
}

function TaskMoveDialog({ copy, bucketLabel, undated, deadline, busy, error, onChange, onSubmit, onClose }) {
  const dialogRef = useRef(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    if(typeof dialog.showModal==='function')dialog.showModal();else dialog.setAttribute('open','');
    return () => { if (dialog.open && typeof dialog.close==='function') dialog.close(); };
  }, []);
  return createPortal(
    <dialog ref={dialogRef} data-task-move-dialog="" aria-label={copy.move}
      style={{position:'fixed',inset:0,margin:'auto',boxSizing:'border-box',
        width:'min(420px, calc(100% - 32px))',maxHeight:'calc(100dvh - 32px)',overflow:'auto',
        padding:20,border:'1px solid var(--app-line,#ddd)',borderRadius:14,
        background:'var(--app-surface,#fff)',color:'var(--app-ink,#171717)',boxShadow:'0 16px 45px #0004'}}
      onCancel={event => {event.preventDefault();if (!busy) onClose();}}>
      <Heading as="h2" size="md" mb="3">{copy.move}: {bucketLabel}</Heading>
      <form onSubmit={event => {event.preventDefault();void onSubmit();}}>
        {!undated && <label>{copy.date}<Input autoFocus type="datetime-local" value={deadline} disabled={busy} required onChange={event=>onChange(event.target.value)} /></label>}
        {error && <Text role="alert" color="red.600" mt="2">{error}</Text>}
        <Flex gap="2" mt="4" justify="flex-end" wrap="wrap">
          <Button type="button" minH="44px" disabled={busy} variant="outline" onClick={onClose}>{copy.cancel}</Button>
          <Button type="submit" minH="44px" disabled={busy || !undated && !deadline}>{copy.save}</Button>
        </Flex>
      </form>
    </dialog>, document.body
  );
}

function TasksView({ rows = [], settings = {} }) {
  const [mode, setMode] = useState('kanban');
  const [now, setNow] = useState(() => new Date());
  const drag = useRef(null), taskDragFootprint=useRef(null), moveOpener = useRef(null);
  const [moving, setMoving] = useState(null), [moveError, setMoveError] = useState('');
  const [deadline, setDeadline] = useState('');
  const [busy, setBusy] = useState(false);
  const copy = {ru:{move:'Перенести срок',date:'Новый срок',save:'Сохранить',cancel:'Отмена',error:'Не удалось изменить срок. Обновите список перед повторной попыткой.'},az:{move:'Son tarixi dəyiş',date:'Yeni son tarix',save:'Saxla',cancel:'Ləğv et',error:'Tarix dəyişmədi. Yenidən cəhddən əvvəl siyahını yeniləyin.'},en:{move:'Move due date',date:'New due date',save:'Save',cancel:'Cancel',error:'Could not change the due date. Refresh before retrying.'}}[window.tenantI18n?.language] || {move:'Move due date',date:'New due date',save:'Save',cancel:'Cancel',error:'Could not change due date.'};
  const editable = task => !busy && task.status !== 'completed' && typeof settings.onMove === 'function' && settings.canMove?.(task) === true;
  const choose = (task, bucket) => {
    if (!editable(task) || !['today','tomorrow','upcoming','later','undated'].includes(bucket) || taskSourceOf(task,settings) === 'kommo' && bucket === 'undated') return;
    const d = new Date(); d.setSeconds(0, 0);
    if (bucket === 'today') {
      d.setHours(18,0,0,0);
      const firstFuture=Math.floor(Date.now()/60000)*60000+60000;
      const endOfDay=new Date(d);endOfDay.setHours(23,59,0,0);
      d.setTime(Math.min(endOfDay.getTime(),Math.max(d.getTime(),firstFuture+4*60000)));
    }
    if (bucket === 'tomorrow') {d.setDate(d.getDate()+1);d.setHours(10,0,0,0);}
    // Range columns do not imply a unique deadline. Let the user choose it.
    if (bucket === 'upcoming') {d.setDate(d.getDate()+2);d.setHours(10,0,0,0);}
    if (bucket === 'later') {d.setDate(d.getDate()+14);d.setHours(10,0,0,0);}
    moveOpener.current = document.activeElement;
    setDeadline(bucket === 'undated' ? '' : new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16));
    setMoving({id:String(task.id || task.kommo_task_id),key:taskKeyOf(task,settings),bucket,view:settings.source});setMoveError('');
  };
  useEffect(() => {if (moving && (moving.view !== settings.source || !rows.some(row => taskKeyOf(row,settings) === moving.key && settings.canMove?.(row) === true))) {setMoving(null);setBusy(false);} }, [rows, settings.source]);
  const closeMove = () => {
    const opener=moveOpener.current,id=moving?.id;
    setMoving(null);
    setTimeout(()=>{
      const host=document.getElementById(settings.target || 'tasksList');
      if(document.querySelector('[data-task-move-dialog][open]')||!host?.isConnected||host.closest('.view:not(.active)'))return;
      if(opener?.isConnected&&opener!==document.body)opener.focus({preventScroll:true});
      else if(id)[...host.querySelectorAll('[data-task-flow-open],[data-task-open-surface]')].find(node=>(node.dataset.taskFlowOpen||node.dataset.taskOpenSurface)===id)?.focus({preventScroll:true});
    },0);
  };
  const submitMove = async () => {
    if (busy || !moving) return;
    const row = rows.find(row => taskKeyOf(row,settings) === moving.key);
    if (!row || !editable(row)) {setMoving(null);return;}
    const due = moving.bucket === 'undated' ? null : new Date(deadline);
    const lang=window.tenantI18n?.language;
    const moveText=(ru,en,az)=>({ru,en,az})[lang]||az;
    const futureError=()=>moveText('Выбери время позже текущего. Если до полуночи не осталось времени, перенеси задачу на завтра.',
      'Choose a future time. If no time remains today, move the task to tomorrow.',
      'Gələcək saatı seçin. Bu gün üçün vaxt qalmayıbsa, tapşırığı sabaha keçirin.');
    if (taskSourceOf(row,settings) === 'kommo' && (!due || due.getTime() <= Date.now())) {setMoveError(futureError());return;}
    if (due && (Number.isNaN(due.getTime()) || taskColumns([{due_at:due.toISOString()}], new Date()).find(g => g.rows.length)?.key !== moving.bucket)) {setMoveError(copy.error);return;}
    setBusy(true);setMoveError('');
    try {await settings.onMove(moving.id,due?.toISOString() || null,row);closeMove();}
    catch(error){
      const code=error?.code||error?.message;
      const message=['invalid_due','board_invalid_deadline','board_deadline_past'].includes(code)?futureError()
        :error?.unknown||code==='board_outcome_unknown'?moveText('Сервер не подтвердил новый срок. Не повторяй перенос; проверь исходный запрос.',
          'The new deadline was not confirmed. Check the original request before trying again.',
          'Yeni son tarix təsdiqlənmədi. Təkrar etməzdən əvvəl ilkin sorğunu yoxlayın.')
        :error?.status===403||code==='task_forbidden'?moveText('Нет доступа к изменению срока этой задачи.',
          'You do not have permission to change this deadline.','Bu tapşırığın son tarixini dəyişmək üçün icazə yoxdur.')
        :['board_conflict','board_source_sync_required','board_changed_since_confirmation','task_conflict','task_stale'].includes(code)
          ?moveText('Задача изменилась или ещё не синхронизирована. Обнови список и проверь текущий срок.',
            'The task changed or has not synced yet. Refresh and check its current deadline.',
            'Tapşırıq dəyişib və ya sinxronizasiya olunmayıb. Siyahını yeniləyib cari son tarixi yoxlayın.')
          :copy.error;
      setMoveError(message);
    }
    finally {setBusy(false);}
  };
  useEffect(() => {
    let timer;
    const resume = () => {clearInterval(timer);const host=document.getElementById(settings.target || 'tasksList');if(!document.hidden&&host?.closest('.view')?.classList.contains('active'))timer=setInterval(()=>setNow(new Date()),60000);};
    const viewChanged = () => {
      resume();
      if (document.getElementById(settings.target || 'tasksList')?.closest('.view:not(.active)')) {
        setMoving(null);setBusy(false);
      }
    };
    resume();document.addEventListener('tenant-view',viewChanged);document.addEventListener('visibilitychange',resume);
    return () => {clearInterval(timer);document.removeEventListener('tenant-view',viewChanged);document.removeEventListener('visibilitychange',resume);};
  }, [settings.target]);
  const c = taskBoardLabels[window.tenantI18n?.language] || taskBoardLabels.az;
  const groups = taskColumns(rows, now);
  const taskDrop=(board,event)=>{
    const task=rows.find(row=>taskKeyOf(row,settings)===drag.current);
    const key=kanbanDropColumn(board,'[data-task-column]',event,taskDragFootprint.current)?.dataset.taskColumn;
    const group=groups.find(item=>item.key===key);
    if(!task||!editable(task)||!group||group.rows.includes(task)||!['today','tomorrow','upcoming','later','undated'].includes(key)
        ||key==='undated'&&taskSourceOf(task,settings)==='kommo')return null;
    return {task,key};
  };
  const clearTaskDrag=()=>{drag.current=null;taskDragFootprint.current=null;};
  const controls = <Flex role="group" aria-label={c.view} data-task-view-controls="" gap="2" wrap="nowrap">
    {['kanban', 'table'].map(value => <Button key={value} size="sm" h="44px" w="44px" minW="44px" p="0" aria-label={c[value]} title={c[value]} aria-pressed={mode === value} variant={mode === value ? 'solid' : 'outline'} onClick={() => setMode(value)}><BoardControlIcon kind={value}/></Button>)}
  </Flex>;
  const controlsTarget = document.getElementById(settings.source === 'all' ? 'allTaskViewControls' : settings.source === 'native' ? 'nativeTaskViewControls' : 'kommoTaskViewControls');
  return <Box data-task-view={mode} minW="0">
    {moving && <TaskMoveDialog copy={copy} bucketLabel={c[moving.bucket]} undated={moving.bucket === 'undated'}
      deadline={deadline} busy={busy} error={moveError} onChange={setDeadline} onSubmit={submitMove} onClose={closeMove}/>}
    {controlsTarget ? createPortal(controls, controlsTarget) : <Box mb="4">{controls}</Box>}
    {mode === 'table' ? <TasksTable rows={rows} settings={settings}/> : !rows.length ? <Empty>{settings.empty || c.empty}</Empty> :
      <Flex data-task-kanban="" data-horizontal-scroll="" gap="4" align="stretch" style={{minHeight:"min(50dvh, 360px)"}} overflowX="auto" pb="3" scrollSnapType="x proximity"
        onDragOver={event=>{if(taskDrop(event.currentTarget,event)){event.preventDefault();event.dataTransfer.dropEffect='move';}}}
        onDrop={event=>{const target=taskDrop(event.currentTarget,event);clearTaskDrag();if(target){event.preventDefault();choose(target.task,target.key);}}}>
        {groups.map(group => <Box key={group.key} data-task-column={group.key}
          flex="0 0 300px" minW="300px" w="300px" bg="app.raised" borderRadius="xl" p="3" scrollSnapAlign="start">
          <Flex data-task-stage-header="" align="center" justify="space-between" mb="3" pb="3" borderBottomWidth="2px" borderColor={group.key === 'overdue' ? 'red.400' : group.key === 'today' ? 'green.400' : 'app.line'} gap="2">
            <Box minW="0"><Text fontSize="xs" color="app.muted">{c.count}</Text><Heading size="sm" overflowWrap="anywhere">{c[group.key]}</Heading></Box>
            <Badge data-task-stage-count="" borderRadius="full" aria-label={`${c.count}: ${group.rows.length}`}>{group.rows.length}</Badge>
          </Flex>
          <Stack gap="3">{group.rows.length ? group.rows.map(task => <Box key={taskKeyOf(task,settings)} data-task-card="" draggable={editable(task)} onDragStart={event=>{if(!editable(task)){event.preventDefault();return;}drag.current=taskKeyOf(task,settings);taskDragFootprint.current=cardDragFootprint(event,event.currentTarget);event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',drag.current);}} onDragEnd={clearTaskDrag}><TasksTable rows={[task]} settings={settings} hideCompletion/>
            {editable(task) && <Button data-task-move-handle="" variant="outline" size="sm" minH="44px" aria-label={copy.move} title={copy.move} style={{touchAction:'none'}} onKeyDown={event=>{if(window.matchMedia('(max-width:700px)').matches && ['Enter',' '].includes(event.key) && settings.onOpen){event.preventDefault();settings.onOpen(String(task.id || task.kommo_task_id),task);}}} onPointerDown={event=>{if(event.pointerType==='mouse')return;drag.current=taskKeyOf(task,settings);taskDragFootprint.current=cardDragFootprint(event,event.currentTarget.closest('[data-task-card]'));event.currentTarget.setPointerCapture(event.pointerId);}} onPointerUp={event=>{if(event.pointerType==='mouse')return;const target=taskDrop(event.currentTarget.closest('[data-task-kanban]'),event);clearTaskDrag();if(target)choose(target.task,target.key);}} onPointerCancel={clearTaskDrag}><svg data-task-move-grip="" aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><circle cx="8" cy="5" r="1.7"/><circle cx="16" cy="5" r="1.7"/><circle cx="8" cy="12" r="1.7"/><circle cx="16" cy="12" r="1.7"/><circle cx="8" cy="19" r="1.7"/><circle cx="16" cy="19" r="1.7"/></svg><span data-task-move-caption="">↔ {copy.move}</span></Button>}
            {editable(task) && <label data-task-move-select=""><Text fontSize="sm">{copy.move}</Text><select aria-label={copy.move} value="" style={{minHeight:44,maxWidth:'100%'}} onChange={event=>choose(task,event.target.value)}><option value="">{copy.move}</option>{['today','tomorrow','upcoming','later','undated'].filter(key=>key!==group.key && !(taskSourceOf(task,settings)==='kommo' && key==='undated')).map(key=><option key={key} value={key}>{c[key]}</option>)}</select></label>}
          </Box>) : <Text textAlign="center" fontSize="sm" color="app.muted" py="4">{c.empty}</Text>}</Stack>
        </Box>)}
      </Flex>}
  </Box>;
}

const nativeDealPipeline = id => 'native|' + encodeURIComponent(String(id));
const dealCardSource = row => row._nativeDeal ? 'native' : 'kommo';
const dealCardRecordId = row => String(row._nativeDeal?.id ?? row.kommo_lead_id);
const dealCardKey = row => dealCardSource(row)+'|'+dealCardRecordId(row);
const dealSourceName = row => dealCardSource(row)==='native' ? 'BeinOne' : 'Kommo';
const nativeDealDisplay = (row, previous=null) => ({...previous, _nativeDeal:row, name:row.title,
  pipeline_id:nativeDealPipeline(row.pipeline_id), status_id:row.stage_id, stage_name:row.stage_name ?? previous?.stage_name,
  pipeline_name:row.pipeline_name, contact_name:row.contact_name, phone:row.phone||row.contact_phone,
  last_message:row.last_message, last_message_kind:row.last_message_kind, last_note:row.last_note, source_updated_at:row.updated_at, synced_at:row.created_at});
function nativeDealCatalog(workflows,language){
  const grouped=new Map();
  for(const row of window.tenantNativeDealOutcome.orderedWorkflows(workflows||[])){
    const id=String(row.pipeline_id);
    if(!grouped.has(id))grouped.set(id,{pipeline_id:nativeDealPipeline(id),original_pipeline_id:id,
      name:row.pipeline_name,can_manage_columns:row.can_manage_columns,can_edit_native_pipeline:row.can_edit_native_pipeline===true,stages:[]});
    grouped.get(id).stages.push({stage_id:row.stage_id,name:window.tenantNativeDealOutcome.stageLabel(row,language),color:row.color,can_edit_stage_layout:row.can_edit_stage_layout===true,system_final:row.system_final===true,outcome:row.outcome,can_rename_stage:row.can_rename_stage===true,can_color_stage:row.can_color_stage===true,
      name_customized:row.name_customized===true,default_name:row.default_name});
  }
  return [...grouped.values()];
}
const placedKommoDisplay = row => row.native_placement?{...row,
  pipeline_id:nativeDealPipeline(row.native_placement.pipeline_id),status_id:row.native_placement.stage_id,
  pipeline_name:row.native_placement.pipeline_name,stage_name:row.native_placement.stage_name,
  stage_color:row.native_placement.stage_color}:row;

function DealTable({ rows = [], customer = false, onOpen, catalog = [], feed = false, bulkFeed }) {
  const cardActivation=useDealCardActivation(onOpen);
  const stages = new Map(dealColumns(rows, catalog).map(stage => [stage.key, stage]));
  const bulk=useDealBulkSelection({rows,keyOf:dealCardKey,enabled:feed&&!customer&&bulkFeed?.bulkEnabled,refresh:bulkFeed?.onBulkRefresh,language:document.documentElement.lang});
  if (!rows.length) return <>{bulk.dialog}<Empty>Bu filtr üzrə məlumat tapılmadı.</Empty></>;
  return (
    <Card.Root
      borderColor="app.line"
      borderRadius="xl"
      overflow="hidden"
      shadow="xs"
    >
      {bulk.toolbar}{bulk.dialog}
      <Table.ScrollArea data-horizontal-scroll="">
        <Table.Root size="sm" minW="760px">
          <Table.Header bg="app.raised">
            <Table.Row>
              {bulk.enabled&&<Table.ColumnHeader width="42px"><input {...bulk.allProps}/></Table.ColumnHeader>}
              <Table.ColumnHeader>
                {customer ? "Müştəri" : "Sövdələşmə"}
              </Table.ColumnHeader>
              <Table.ColumnHeader>Mərhələ</Table.ColumnHeader>
              <Table.ColumnHeader>{({ru:'Переписка и заметки',az:'Yazışma və qeydlər',en:'Messages and notes'})[document.documentElement.lang] || 'Yazışma və qeydlər'}</Table.ColumnHeader>
              <Table.ColumnHeader>Yenilənib</Table.ColumnHeader>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {rows.map((deal) => (
              <Table.Row
                key={dealCardKey(deal)}
                cursor="pointer"
                _hover={{ bg: "app.raised" }}
                {...cardActivation(feed?dealCardKey(deal):deal.kommo_lead_id)}
                data-deal-open-surface={dealCardRecordId(deal)}
                data-deal-source={feed?dealCardSource(deal):undefined}
                role="row"
                aria-label={deal.contact_name || deal.name}
                bg={bulk.enabled&&bulk.selected.has(dealCardKey(deal))?"app.raised":undefined}
              >
                {bulk.enabled&&<Table.Cell><label style={{display:"inline-flex",padding:"6px",cursor:"pointer"}}><input {...bulk.rowProps(deal)}/></label></Table.Cell>}
                <Table.Cell>
                  <Text fontWeight="600" color="app.ink">
                    {customer ? deal.contact_name || deal.name : deal.name}
                  </Text>
                  <CompanyPriorityBadge companies={deal._nativeDeal?.new_companies || deal.new_companies}/>
                  <Text fontSize="xs" color="app.muted">
                    {(customer ? deal.phone : [deal.contact_name,deal.phone].filter(Boolean).join(" · ")) || "Məlumat yoxdur"}{feed&&<span> · {dealSourceName(deal)}</span>}
                  </Text>
                </Table.Cell>
                <Table.Cell>
                  <DealStageBadge name={stages.get(`${deal.pipeline_id}:${deal.status_id}`)?.name || deal.stage_name || "Mərhələ"} appearance={stages.get(`${deal.pipeline_id}:${deal.status_id}`)?.appearance}/>
                </Table.Cell>
                <Table.Cell maxW="330px">
                  {hasDealActivity(deal) ? <DealCardActivity deal={deal}/> :
                    <Text truncate color="app.muted">{deal.last_message || "Son mesaj yoxdur"}</Text>}
                </Table.Cell>
                <Table.Cell whiteSpace="nowrap">
                  {formatDate(deal.source_updated_at || deal.synced_at)}
                </Table.Cell>
              </Table.Row>
            ))}
          </Table.Body>
        </Table.Root>
      </Table.ScrollArea>
    </Card.Root>
  );
}

const externalActivityText = value => typeof value==='string' ? value.trim() : '';
const mediaPreviewLabels = {
  az: {audio:"Səsli mesaj", image:"Şəkil", video:"Video", file:"Fayl"},
  ru: {audio:"Голосовое сообщение", image:"Фото", video:"Видео", file:"Файл"},
  en: {audio:"Voice message", image:"Photo", video:"Video", file:"File"},
};
const dealLatestActivityMessage = deal =>
  externalActivityText(deal.last_message) ||
  ((mediaPreviewLabels[document.documentElement.lang] || mediaPreviewLabels.az)[deal.last_message_kind] || '');
const hasDealActivity = deal =>
  (dealLatestActivityMessage(deal) || externalActivityText(deal.last_note?.text));
function DealCardActivity({deal}) {
  const message=dealLatestActivityMessage(deal);
  const note=externalActivityText(deal.last_note?.text);
  const labels=({ru:['Последнее сообщение','Последняя заметка'],az:['Son mesaj','Son qeyd'],en:['Latest message','Latest note']})[document.documentElement.lang] || ['Son mesaj','Son qeyd'];
  return <Stack gap="2" mt="2" minW="0">
    {message && <Box data-deal-last-message="" minW="0">
      <Text fontSize="xs" color="app.muted" mb="0.5">{labels[0]}</Text>
      <Text data-deal-preview="" data-deal-message-text="" fontSize="sm" color="app.ink" lineClamp="2" overflowWrap="anywhere">{message}</Text>
    </Box>}
    {note && <Box data-deal-last-note="" style={{backgroundColor:"color-mix(in srgb, var(--app-surface, white) 87%, #f4ac45 13%)",borderInlineStart:"3px solid #e8a54d"}} borderRadius="md" px="2" py="1.5" minW="0">
      <Text fontSize="xs" fontWeight="600" color="app.ink" mb="0.5">{labels[1]}</Text>
      <Text data-deal-note-text="" fontSize="sm" color="app.ink" lineClamp="2" overflowWrap="anywhere">{note}</Text>
    </Box>}
  </Stack>;
}

function dealCardPreview(deal) {
  if (deal.last_message) return deal.last_message;
  const name = String(deal.name || '').trim();
  return name === `Lead #${deal.kommo_lead_id}` ? '' : name;
}

function DealKanban({ rows = [], catalog = [], hidden = [], onOpen, moveTargets = [], moveSources = [], completionApproval = false, moveContext, feed }) {
  const cardActivation=useDealCardActivation(onOpen);
  const [displayRows,setDisplayRows]=useState(rows),[pending,setPending]=useState(''),[moveError,setMoveError]=useState('');
  const moveFailure=useRef(null);
  const drag=useRef(null),dealDragFootprint=useRef(null),busy=useRef(false),moveSnapshots=useRef(new Map()),revision=useRef(0),alive=useRef(true);
  const checkFailure=async failure=>{
    if(!failure||moveFailure.current!==failure||busy.current)return;
    const serial=revision.current;busy.current=true;setPending(dealCardKey(failure.row));
    try{
      const result=await verifyKommoDealMove(failure.row,failure.stage,failure.context);
      if(!result&&alive.current&&serial===revision.current&&moveFailure.current===failure){
        moveFailure.current=null;
        setMoveError(document.documentElement.lang==='ru'?'Не удалось проверить перенос: сохранённый запрос отсутствует.':document.documentElement.lang==='en'?'Cannot verify the move: its saved request is missing.':'Yerdəyişməni yoxlamaq mümkün deyil: saxlanmış sorğu yoxdur.');
      }
      if(result&&alive.current&&serial===revision.current&&moveFailure.current===failure){
        moveFailure.current=null;setMoveError('');
        moveSnapshots.current.set(dealCardKey(result),{row:result,confirmed:true,baseRevision:failure.row.source_revision,sourceRevision:result.source_revision});
        setDisplayRows(values=>values.map(item=>String(item.kommo_lead_id)===String(result.kommo_lead_id)?result:item));
      }
    }catch(error){
      if(alive.current&&serial===revision.current&&moveFailure.current===failure){
        setMoveError(error.message);
        if(!hasPendingKommoDealMove(failure.row,failure.stage,failure.context))moveFailure.current=null;
      }
    }
    finally{if(alive.current&&serial===revision.current){busy.current=false;setPending('');}}
  };
  useEffect(()=>{
    const failure=moveFailure.current;if(!failure||busy.current)return;
    const observed=rows.find(row=>String(row.kommo_lead_id)===String(failure.row.kommo_lead_id));
    if(!observed||!canIdentifyKommoDeal(observed)||String(observed.pipeline_id)!==String(failure.row.pipeline_id)||String(observed.status_id)!==String(failure.stage)||observed.source_revision===failure.row.source_revision||observed.source_revision===failure.checkedRevision)return;
    failure.checkedRevision=observed.source_revision;void checkFailure(failure);
  },[rows,moveError,pending]);
  const moveRevision=row=>feed?.offlineKommo===true&&row.native_placement?row.native_placement_revision:row.source_revision;
  useEffect(()=>{setDisplayRows(previous=>rows.map(row=>{const key=dealCardKey(row),snapshot=moveSnapshots.current.get(key),observed=moveRevision(row);if(!snapshot)return row;if(snapshot.confirmed&&snapshot.sourceRevision&&observed===snapshot.sourceRevision){moveSnapshots.current.delete(key);return row;}if(snapshot.confirmed&&snapshot.baseRevision&&observed&&observed!==snapshot.baseRevision&&observed!==snapshot.sourceRevision){moveSnapshots.current.delete(key);return row;}return snapshot.row||previous.find(item=>dealCardKey(item)===key)||row;}));},[rows]);
  useEffect(()=>{alive.current=true;setDisplayRows(rows);const clear=()=>{revision.current++;drag.current=null;moveSnapshots.current.clear();moveFailure.current=null;busy.current=false;setPending('');setMoveError('');setDisplayRows([]);};let scope=dealProfileScope();const changed=event=>{const next=dealProfileScope(event.detail||{});if(!event.detail?.member||next!==scope){scope=next;clear();}};const invalid=()=>clear();document.addEventListener('tenant-profile',changed);document.addEventListener('tenant-auth-invalid',invalid);return()=>{alive.current=false;clear();document.removeEventListener('tenant-profile',changed);document.removeEventListener('tenant-auth-invalid',invalid);};},[]);
  const targets=row=>row._nativeDeal?(feed?.nativeUpdate===true&&row._nativeDeal.actions?.update===true?catalog.find(p=>p.pipeline_id===row.pipeline_id)?.stages?.map(t=>({...t,pipeline_id:row.pipeline_id}))||[]:[]):moveSources.some(s=>String(s.pipeline_id)===String(row.pipeline_id)&&String(s.stage_id)===String(row.status_id))?moveTargets.filter(t=>String(t.pipeline_id)===String(row.pipeline_id)):[];
  const identifiable=row=>row._nativeDeal?!!row._nativeDeal.updated_at:canIdentifyKommoDeal(row);
  const editable=row=>!!(row._nativeDeal?feed?.onNativeMove:moveContext)&&targets(row).length>0;
  const retained=row=>feed?.offlineKommo===true&&!row._nativeDeal&&!!row.native_placement;
  const retainedTargets=row=>{
    const pipeline=String(row.native_placement?.pipeline_id||'');
    if(!retained(row)||!feed.onRetainedMove||feed.nativeUpdate!==true||!pipeline||
       !/^[a-f0-9]{64}$/.test(row.native_placement_revision||'')||row.pipeline_id!==nativeDealPipeline(pipeline))return [];
    const visible=catalog.find(entry=>entry.pipeline_id===row.pipeline_id)?.stages||[];
    return (feed.nativeWorkflows||[]).filter(stage=>stage.can_place_kommo===true&&String(stage.pipeline_id)===pipeline&&
      String(stage.stage_id)!==String(row.status_id)&&visible.some(item=>String(item.stage_id)===String(stage.stage_id)))
      .map(stage=>({...stage,pipeline_id:row.pipeline_id}));
  };
  const dragTargets=row=>retained(row)?retainedTargets(row):targets(row);
  const movable=row=>!busy.current&&(retained(row)?retainedTargets(row).length>0:
    editable(row)&&identifiable(row)&&!!(row._nativeDeal||row.raw?.updated_at||row.source_updated_at));
  const move=async(row,stage)=>{
    const local=retained(row);
    if(!local&&!row._nativeDeal&&moveFailure.current){void checkFailure(moveFailure.current);return;}
    const target=dragTargets(row).find(t=>String(t.stage_id)===String(stage));
    if(!movable(row)||String(row.status_id)===String(stage)||!target)return;
    const serial=revision.current,key=dealCardKey(row),optimistic=local?placedKommoDisplay({...row,
      native_placement:{...row.native_placement,stage_id:stage,stage_name:target.stage_name,stage_color:target.color}}):{...row,status_id:stage};
    busy.current=true;moveSnapshots.current.set(key,{row:optimistic,confirmed:false,sourceRevision:''});setPending(key);setMoveError('');
    setDisplayRows(values=>values.map(item=>dealCardKey(item)===key?optimistic:item));
    try{
      const result=local?placedKommoDisplay({...row,...await feed.onRetainedMove(row,stage)}):
        row._nativeDeal?nativeDealDisplay({...row._nativeDeal,...await feed.onNativeMove(row._nativeDeal,stage)},row):await moveKommoDeal(row,stage,moveContext);
      if(alive.current&&serial===revision.current){
        if(row._nativeDeal)moveSnapshots.current.delete(key);
        else moveSnapshots.current.set(key,{row:result,confirmed:true,baseRevision:moveRevision(row),sourceRevision:moveRevision(result)});
        setDisplayRows(values=>values.map(item=>dealCardKey(item)===key?result:item));
      }
    }catch(e){
      if(alive.current&&serial===revision.current){
        moveSnapshots.current.delete(key);
        if(!local&&!row._nativeDeal&&hasPendingKommoDealMove(row,stage,moveContext))moveFailure.current={row,stage,context:moveContext,checkedRevision:null};
        setDisplayRows(values=>values.map(item=>dealCardKey(item)===key?row:item));setMoveError(e.message);
      }
    }finally{if(alive.current&&serial===revision.current){busy.current=false;setPending('');}}
  };
  const combined=feed?.sources.includes('native')&&feed?.sources.includes('kommo');
  const groups = useMemo(() => {
    return visibleDealColumns(displayRows,catalog,hidden,combined);
  }, [displayRows,catalog,hidden,combined]);
  const dropStage=(row,key)=>row?dealDropStage(row,groups.find(group=>group.key===key),dragTargets(row)):null;
  const dealDrop=(board,event)=>{
    const row=drag.current,key=kanbanDropColumn(board,'[data-deal-drop-column]',event,dealDragFootprint.current)?.dataset.dealDropColumn;
    const stage=dropStage(row,key);
    return row&&stage!=null&&String(stage)!==String(row.status_id)?{row,stage}:null;
  };
  const clearDealDrag=()=>{drag.current=null;dealDragFootprint.current=null;};
  if (!groups.length) return <Empty>Kanbanda sövdələşmə yoxdur.</Empty>;
  return (
    <Box>{completionApproval&&<Text fontSize="sm" color="app.muted">{document.documentElement.lang==='ru'?'Для успешного завершения используйте «Завершить сделку»: требуется подтверждение.':document.documentElement.lang==='en'?'Use Complete deal for successful completion: approval is required.':'Uğurlu tamamlamaq üçün «Sövdələşməni tamamla» istifadə edin: təsdiq tələb olunur.'}</Text>}{moveError&&<Box><Text role="alert">{moveError}</Text>{moveFailure.current&&<Button size="sm" disabled={!!pending} onClick={()=>void checkFailure(moveFailure.current)}>{document.documentElement.lang==='ru'?'Проверить':document.documentElement.lang==='en'?'Check':'Yoxla'}</Button>}</Box>}<Flex data-deal-kanban="" data-horizontal-scroll="" gap="4" align="stretch" style={{minHeight:"min(50dvh, 360px)"}} overflowX="auto" pb="3"
      onDragOver={event=>{if(dealDrop(event.currentTarget,event)){event.preventDefault();event.dataTransfer.dropEffect='move';}}}
      onDrop={event=>{const target=dealDrop(event.currentTarget,event);clearDealDrag();if(target){event.preventDefault();void move(target.row,String(target.stage));}}}>
      {groups.map(({key, pipeline, name: stage, appearance, rows: items, pipelineRecord, stageRecord,aliases},index) => (
        <Box
          key={key}
          data-kommo-stage-key={pipelineRecord?.original_pipeline_id?undefined:key}
          data-combined-deal-stage={aliases?.length===2?'':undefined}
          data-native-stage={pipelineRecord?.original_pipeline_id?stageRecord.stage_id:undefined}
          data-native-pipeline={pipelineRecord?.original_pipeline_id}
          data-deal-drop-column={key}
          minW="300px"
          w="300px"
          bg="app.raised"
          borderRadius="xl"
          p="3"
        >
          <Flex data-deal-stage-header="" align="center" justify="space-between" mb="3" pb="3" borderBottomWidth="2px" borderColor={appearance.color} gap="2">
            <Box minW="0"><Text fontSize="xs" color="app.muted">{pipeline}</Text><Heading size="sm" overflowWrap="anywhere">{stage}</Heading></Box>
            <Badge borderRadius="full">{items.length}</Badge>

          </Flex>
          <Stack gap="3">
            {items.map((deal) => (
              <Card.Root
                key={dealCardKey(deal)}
                draggable={movable(deal)}
                aria-busy={pending===dealCardKey(deal)}
                onDragStart={event=>{if(!movable(deal)){event.preventDefault();return;}drag.current=deal;dealDragFootprint.current=cardDragFootprint(event,event.currentTarget);event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',dealCardKey(deal));}}
                onDragEnd={clearDealDrag}
                borderWidth="1px"
                borderColor="app.line"
                shadow="xs"
                cursor="pointer"
                _hover={{ shadow: "md", borderColor: "brand.500" }}
                {...cardActivation(feed?dealCardKey(deal):deal.kommo_lead_id)}
                data-deal-open-surface={dealCardRecordId(deal)}
                data-deal-source={feed?dealCardSource(deal):undefined}
                data-native-deal-card={deal._nativeDeal?dealCardRecordId(deal):undefined}
                aria-label={deal.contact_name || deal.name}
              >
                <Card.Body p="4">
                  <Text fontWeight="600">{deal.contact_name || dealCardPreview({...deal,last_message: ''}) || (document.documentElement.lang === 'ru' ? 'Сделка' : document.documentElement.lang === 'en' ? 'Deal' : 'Sövdələşmə')}</Text>
                  <CompanyPriorityBadge companies={deal._nativeDeal?.new_companies || deal.new_companies}/>
                  {retained(deal)&&pending===dealCardKey(deal)&&<Spinner size="xs" data-retained-deal-move-spinner="" aria-hidden="true"/>}
                  {editable(deal)&&<Box><DealStageSelect compact appearance={appearance} aria-label={document.documentElement.lang==='ru'?'Изменить этап':document.documentElement.lang==='en'?'Change stage':'Mərhələni dəyiş'} disabled={!!pending||!identifiable(deal)} title={!identifiable(deal)?(document.documentElement.lang==='ru'?'Сначала синхронизируйте и обновите сделки':document.documentElement.lang==='en'?'Sync and refresh deals first':'Əvvəlcə sövdələşmələri sinxronlaşdırıb yeniləyin'):undefined} value={deal.status_id} onChange={event=>move(deal,event.target.value)} >{catalog.filter(p=>String(p.pipeline_id)===String(deal.pipeline_id)).flatMap(p=>(p.stages||[]).filter(t=>String(t.stage_id)===String(deal.status_id)||targets(deal).some(a=>String(a.stage_id)===String(t.stage_id))).map(t=><option key={t.stage_id} value={t.stage_id}>{t.name}</option>))}</DealStageSelect>{!identifiable(deal)&&<Text fontSize="xs" color="app.muted">{document.documentElement.lang==='ru'?'Сначала синхронизируйте и обновите сделки':document.documentElement.lang==='en'?'Sync and refresh deals first':'Əvvəlcə sövdələşmələri sinxronlaşdırıb yeniləyin'}</Text>}</Box>}
                  <Text fontSize="sm" color="app.muted">
                    {deal.phone || "Telefon yoxdur"}{feed&&<span> · {dealSourceName(deal)}</span>}
                  </Text>
                  {hasDealActivity(deal) ? <DealCardActivity deal={deal}/> :
                    !!dealCardPreview(deal) && dealCardPreview(deal)!==(deal.contact_name||dealCardPreview({...deal,last_message:''})) && <Text data-deal-preview="" mt="2" fontSize="xs" color="app.muted" lineClamp="2">
                    {dealCardPreview(deal)}
                  </Text>}
                  <Flex
                    mt="3"
                    justify="space-between"
                    fontSize="xs"
                    color="app.muted"
                  >
                    <span>
                      {formatDate(deal.source_updated_at || deal.synced_at)}
                    </span>
                    {deal._nativeDeal&&deal._nativeDeal.actions?.update===true&&feed?.onNativeDetail&&<Button size="xs" variant="ghost" data-native-open={`deal:${dealCardRecordId(deal)}`} onClick={event=>{event.stopPropagation();feed.onNativeDetail(dealCardRecordId(deal));}}>{document.documentElement.lang==='ru'?'Открыть':document.documentElement.lang==='en'?'Open':'Aç'}</Button>}
                  </Flex>
                </Card.Body>
              </Card.Root>
            ))}
          </Stack>
        </Box>
      ))}
    </Flex></Box>
  );
}

const dealColumnCopy = {
  ru: {columns:"Столбцы", hint:"Выберите этапы. Настройка сохраняется только для вашего аккаунта.", save:"Сохранить", cancel:"Отмена", retry:"Повторить", error:"Не удалось загрузить настройки", table:"Таблица"},
  az: {columns:"Sütunlar", hint:"Mərhələləri seçin. Ayarlar yalnız sizin hesabınız üçün saxlanılır.", save:"Saxla", cancel:"Ləğv et", retry:"Yenidən yoxla", error:"Ayarlar yüklənmədi", table:"Cədvəl"},
  en: {columns:"Columns", hint:"Choose stages. Settings are saved only for your account.", save:"Save", cancel:"Cancel", retry:"Retry", error:"Could not load settings", table:"Table"}
};
const dealPipelineKey=p=>p.original_pipeline_id?'native|'+p.original_pipeline_id:'kommo|'+p.pipeline_id;
const pipelineLabelKey=p=>String(p.name||'').normalize('NFKC').trim().replace(/\s+/gu,' ').toLowerCase();
const pipelineCopy={
  ru:{field:'Воронка',all:'Все воронки',create:'Создать воронку',name:'Название воронки',stage:'Первый этап',stageDefault:'Новая',save:'Создать',cancel:'Отмена',failed:'Не удалось подтвердить создание. Можно повторить тот же запрос.',selectFailed:'Воронка создана, но выбор не сохранился. Выберите её из списка.'},
  az:{field:'Satış vərəqi',all:'Bütün vərəqlər',create:'Vərəq yarat',name:'Vərəqin adı',stage:'İlk mərhələ',stageDefault:'Yeni',save:'Yarat',cancel:'Ləğv et',failed:'Yaradılma təsdiqlənmədi. Eyni sorğunu təkrarlaya bilərsiniz.',selectFailed:'Vərəq yaradıldı, amma seçim saxlanmadı. Siyahıdan seçin.'},
  en:{field:'Pipeline',all:'All pipelines',create:'Create pipeline',name:'Pipeline name',stage:'First stage',stageDefault:'New',save:'Create',cancel:'Cancel',failed:'Creation was not confirmed. You can retry the same request.',selectFailed:'Pipeline created, but the selection was not saved. Select it from the list.'},
};
function DealPipelinePicker({feed,groups,language,selected}) {
  const c=pipelineCopy[language]||pipelineCopy.az;
  const [draft,setDraft]=useState(null),[pending,setPending]=useState(false),[message,setMessage]=useState('');
  const flight=useRef(false),trigger=useRef(null);
  const member=window.tenantProfileSnapshot?.member;
  const identity=member?.active===true&&feed.canCreatePipeline===true?JSON.stringify([member.tenant_id,member.telegram_id]):'';
  const close=()=>{if(!flight.current)setDraft(null);};
  useEffect(()=>{setDraft(null);setMessage('');},[identity]);
  const submit=async event=>{
    event.preventDefault();
    if(flight.current||!draft||!identity||!draft.name.trim()||!draft.stage.trim())return;
    const data={source:'native',action:'create_pipeline',pipeline_id:draft.id,name:draft.name.trim(),initial_stage:draft.stage.trim()};
    const stillCurrent=()=>{const m=window.tenantProfileSnapshot?.member;return m?.active===true&&identity===JSON.stringify([m.tenant_id,m.telegram_id]);};
    const query=new URLSearchParams({expected_tenant_id:member.tenant_id,expected_user_id:String(member.telegram_id)});
    flight.current=true;setPending(true);setMessage('');
    try{
      const reply=await api('/api/platform/crm/board-columns?'+query,{method:'POST',body:JSON.stringify(data)});
      if(!stillCurrent())return;
      if(String(reply.pipeline?.pipeline_id)!==draft.id)throw Error('invalid_pipeline_receipt');
      setDraft(null);
      try{if(!await feed.onPipelineCreated?.(draft.id)&&stillCurrent())setMessage(c.selectFailed);}
      catch{if(stillCurrent())setMessage(c.selectFailed);}
    }catch{if(stillCurrent())setMessage(c.failed);}
    finally{flight.current=false;setPending(false);}
  };
  return <>
    <Flex align="flex-end" gap="2">
      <label><span>{c.field}</span><select aria-label={c.field} value={selected} disabled={pending||feed.preferenceBusy} onChange={e=>void feed.onPipeline(e.target.value)}>
        <option value="all">{c.all}</option>
        {selected!=='all'&&!groups.some(({pipeline})=>dealPipelineKey(pipeline)===selected)&&
          <option value={selected} disabled>{({ru:'Воронка недоступна',en:'Pipeline unavailable',az:'Vərəq əlçatan deyil'})[language]}</option>}
        {groups.map(({pipeline})=><option key={dealPipelineKey(pipeline)} value={dealPipelineKey(pipeline)}>{pipeline.name}{groups.some(({pipeline:peer})=>peer!==pipeline&&pipelineLabelKey(peer)===pipelineLabelKey(pipeline))?' · '+(pipeline.original_pipeline_id?'BeinOne':'Kommo'):''}</option>)}
      </select></label>
      {identity&&<Button ref={trigger} variant="outline" aria-label={c.create} title={c.create} disabled={pending||feed.preferenceBusy}
        onClick={()=>{setMessage('');setDraft({id:'native-'+crypto.randomUUID(),name:'',stage:c.stageDefault});}}>+</Button>}
    </Flex>
    {!draft&&message&&<Text role="alert" fontSize="sm">{message}</Text>}
    <Dialog.Root open={!!(draft&&identity)} finalFocusEl={()=>trigger.current} onOpenChange={e=>{if(!e.open)close();}} placement="center" size="sm">
      <Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content bg="app.surface" color="app.ink">
        <Dialog.Header><Dialog.Title>{c.create}</Dialog.Title></Dialog.Header>
        {draft&&<form onSubmit={submit}><Dialog.Body><Stack gap="3">
          <label>{c.name}<Input mt="1" value={draft.name} required maxLength={180} disabled={pending||!!message} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
          <label>{c.stage}<Input mt="1" value={draft.stage} required maxLength={180} disabled={pending||!!message} onChange={e=>setDraft({...draft,stage:e.target.value})}/></label>
          {message&&<Text role="alert">{message}</Text>}
        </Stack></Dialog.Body>
        <Dialog.Footer><Button variant="outline" type="button" disabled={pending} onClick={close}>{c.cancel}</Button>
          <Button type="submit" loading={pending} disabled={!draft.name.trim()||!draft.stage.trim()}>{c.save}</Button></Dialog.Footer></form>}
      </Dialog.Content></Dialog.Positioner></Portal>
    </Dialog.Root>
  </>;
}
function DealsView({ rows = [], customer = false, onOpen, feed }) {
  const offlineKommo=feed?.offlineKommo===true;
  const loadKommo=!feed||!offlineKommo&&feed.sources.includes("kommo");
  const [localMode, setMode] = useState(() => {try {return localStorage.getItem("tenant-deal-view") === "table" ? "table" : "kanban";} catch {return "kanban";}});
  const mode=feed?.mode||localMode;
  const changeMode = value => {if(feed){feed.onMode?.(value);return;}setMode(value); try {localStorage.setItem("tenant-deal-view", value);} catch {}};
  const [data, setData] = useState(null), [error, setError] = useState("");
  const [open, setOpen] = useState(false), [draft, setDraft] = useState([]), [saving, setSaving] = useState(false), [stageQuery,setStageQuery]=useState('');
  const [nativeDraft,setNativeDraft]=useState([]);
  const [language, setLanguage] = useState(document.documentElement.lang || "az");
  const generation = useRef(0), catalogRead = useRef(0), alive = useRef(false), columnTrigger = useRef(null);
  const load = async (retain = false) => {
    const token = retain===true?generation.current:++generation.current, read = ++catalogRead.current;
    const current = () => alive.current && token === generation.current && read === catalogRead.current;
    if(retain!==true){setData(null);setError("");setOpen(false);setSaving(false);}
    try { const response = await api("/api/platform/crm/deal-board-preferences");
      if(current())setData(previous=>retain===true&&previous?{...response,hidden_stage_keys:previous.hidden_stage_keys}:response);
    } catch (e) { if(current()&&retain!==true)setError(e.message); }
  };
  useEffect(() => {
    if (customer) return;
    alive.current = true;
    const scope = profile => dealProfileScope(profile||{});
    let identity = scope(window.tenantProfileSnapshot);
    const changed = event => {const next = scope(event.detail);if (next !== identity) {identity = next;setDraft([]);setNativeDraft([]);setOpen(false);setSaving(false);setError('');if(loadKommo)load();}};
    const invalid = () => {identity = '';generation.current++;setData(null);setDraft([]);setNativeDraft([]);setOpen(false);setSaving(false);setError('');};
    const relabel = () => setLanguage(document.documentElement.lang || "az");
    const refreshed = event => {
      const member=window.tenantProfileSnapshot?.member;
      if(loadKommo&&member&&event.detail?.resources?.includes('leads')&&event.detail.tenant_id===member.tenant_id
          &&event.detail.expected_user_id===String(member.telegram_id))void load(true);
    };
    if(loadKommo)load(); document.addEventListener("tenant-profile", changed); document.addEventListener("tenant-auth-invalid", invalid); document.addEventListener("tenant-language", relabel);
    document.addEventListener("tenant-crm-sync-complete",refreshed);
    return () => {alive.current = false; generation.current++; document.removeEventListener("tenant-profile", changed); document.removeEventListener("tenant-auth-invalid", invalid); document.removeEventListener("tenant-language", relabel);document.removeEventListener("tenant-crm-sync-complete",refreshed);};
  }, [customer,loadKommo]);
  const copy = dealColumnCopy[language] || dealColumnCopy.az;
  const save = async () => {
    if (saving) return;
    const token = generation.current; setSaving(true); setError("");
    try {
      if(loadKommo&&JSON.stringify(draft)!==JSON.stringify(data?.hidden_stage_keys||[])){
        const response=await api("/api/platform/crm/deal-board-preferences", {method:"POST",body:JSON.stringify({hidden_stage_keys:draft})});
        if(alive.current&&token===generation.current){catalogRead.current++;setData(response);}
      }
      if(!alive.current||token!==generation.current)return;
      if(feed?.onNativeStageVisibility&&JSON.stringify(nativeDraft)!==JSON.stringify(feed.nativeHiddenStages||[])){
        if(!await feed.onNativeStageVisibility(nativeDraft))throw Error(copy.error);
      }
      if(alive.current&&token===generation.current)setOpen(false);
    } catch(e) {if (alive.current && token === generation.current) setError(e.message);}
    finally {if (alive.current && token === generation.current) setSaving(false);}
  };
  const saveKommoColumns=pipeline=>{
    catalogRead.current++;
    setData(previous=>previous?{...previous,catalog:previous.catalog.map(item=>String(item.pipeline_id)===String(pipeline.pipeline_id)?pipeline:item)}:previous);
  };
  const kommoColumnTools=useBoardColumnTools('kommo',saveKommoColumns);
  const nativeColumnTools=useBoardColumnTools('native',pipeline=>feed?.onNativeColumnsSaved?.(pipeline));
  const columnBusy=saving||kommoColumnTools.busy||nativeColumnTools.busy;
  const nativeCatalog = useMemo(()=>nativeDealCatalog(feed?.nativeWorkflows,language),[feed?.nativeWorkflows,language]);
  const fullRows = useMemo(()=>feed?[...rows.map(placedKommoDisplay),...feed.nativeRows.map(row=>nativeDealDisplay(row)),...(feed.savedNative||[]).map(row=>nativeDealDisplay(row))]:rows,[rows,feed?.nativeRows,feed?.savedNative]);
  const click = key => feed?onOpen(String(key).slice(0,String(key).indexOf('|')),String(key).slice(String(key).indexOf('|')+1)):onOpen(key);
  const catalog = loadKommo ? data?.catalog || [] : [];
  const allCatalog=[...catalog,...nativeCatalog];
  const outcome=feed?.nativeOutcome||'open',terminal=window.tenantNativeDealOutcome;
  const isUnsorted=name=>['неразобранное','unsorted'].includes(String(name||'').normalize('NFKC').trim().toLowerCase());
  const ordinaryInbox=stage=>!terminal.finalOutcome(stage)&&isUnsorted(stage.name);
  const unsortedKeys=new Set(allCatalog.flatMap(p=>(p.stages||[]).filter(ordinaryInbox).map(stage=>String(p.pipeline_id)+':'+stage.stage_id)));
  const boardRows=fullRows.filter(row=>!unsortedKeys.has(String(row.pipeline_id)+':'+row.status_id)&&
    (row._nativeDeal?.closure_outcome||!isUnsorted(row.stage_name))&&(!row._nativeDeal||terminal.rowMatches(row._nativeDeal,outcome)));
  const fullCatalog=allCatalog.map(p=>({...p,stages:(p.stages||[]).filter(stage=>!ordinaryInbox(stage))}));

  const selectedPipeline=feed?.pipeline||'all';
  const explicit=selectedPipeline!=='all';
  const chosen=explicit?fullCatalog.find(p=>dealPipelineKey(p)===selectedPipeline):null;
  const selectedCatalog=explicit?(chosen?[chosen]:[]):fullCatalog;
  const filteredCatalog=selectedCatalog.map(p=>p.original_pipeline_id?{...p,stages:p.stages.filter(stage=>terminal.columnMatches(stage,outcome))}:p);
  const filteredRows=explicit?boardRows.filter(row=>chosen&&String(row.pipeline_id)===String(chosen.pipeline_id)):boardRows;
  const groups=fullCatalog.map(pipeline=>({pipeline}));
  const settingsGroups=dealSettingsGroups(selectedCatalog);
  const pipelineTarget=document.getElementById("dealPipelineControls");

  if (customer) return <DealTable rows={rows} customer onOpen={onOpen} />;
  const hidden = loadKommo ? data?.hidden_stage_keys || [] : [];
  const nativeHidden=feed?.nativeHiddenStages||[];
  const canChooseNative=Boolean(feed?.onNativeStageVisibility&&nativeCatalog.length);
  const showColumnSettings=loadKommo||canChooseNative||Boolean(feed?.sources.includes('native'));
  const emptyColumnSettings=({ru:'Нет активных внутренних воронок. Создайте воронку кнопкой «+» рядом со списком.',en:'No active internal pipelines. Use “+” next to the pipeline picker to create one.',az:'Aktiv daxili vərəq yoxdur. Yeni vərəq yaratmaq üçün siyahının yanındakı «+» düyməsinə basın.'})[language]||'Aktiv daxili vərəq yoxdur.';

  const nativeStageKey=(p,stage)=>JSON.stringify([String(p.original_pipeline_id),String(stage.stage_id)]);
  const nativeBoardHidden=nativeCatalog.flatMap(p=>p.stages
    .filter(stage=>!terminal.finalOutcome(stage)&&nativeHidden.includes(nativeStageKey(p,stage)))
    .map(stage=>String(p.pipeline_id)+':'+stage.stage_id));
  const visibleKeys = new Set(visibleDealColumns(filteredRows,filteredCatalog,[...hidden,...nativeBoardHidden],
    feed?.sources.includes('native')&&feed?.sources.includes('kommo')).flatMap(column=>column.rows.map(dealCardKey)));
  const visibleRows = filteredRows.filter(row=>visibleKeys.has(dealCardKey(row)));
  const controls = <Flex data-deal-view-controls="" justify="flex-end" gap="2" wrap="nowrap">
      {showColumnSettings&&<Button ref={columnTrigger} size="sm" h="44px" w="44px" minW="44px" p="0" aria-label={copy.columns} title={copy.columns} variant="outline" disabled={(loadKommo&&!data)||columnBusy} onClick={() => {setDraft([...hidden]);setNativeDraft([...nativeHidden]);setStageQuery('');setOpen(true);}}><BoardControlIcon kind="settings"/></Button>}
      <Button size="sm" h="44px" w="44px" minW="44px" p="0" aria-label={copy.table} title={copy.table} aria-pressed={mode === "table"} disabled={!!feed?.preferenceBusy} variant={mode === "table" ? "solid" : "outline"} onClick={() => changeMode("table")}><BoardControlIcon kind="table"/></Button>
      <Button size="sm" h="44px" w="44px" minW="44px" p="0" aria-label="Kanban" title="Kanban" aria-pressed={mode === "kanban"} disabled={!!feed?.preferenceBusy} variant={mode === "kanban" ? "solid" : "outline"} onClick={() => changeMode("kanban")}><BoardControlIcon kind="kanban"/></Button>
    </Flex>;
  const controlsTarget = document.getElementById("dealViewControls");
  return <Stack gap="3">
    {controlsTarget ? createPortal(controls, controlsTarget) : controls}
    {pipelineTarget&&feed?.onPipeline&&createPortal(<DealPipelinePicker feed={feed} groups={groups} language={language} selected={selectedPipeline}/>,pipelineTarget)}
    {loadKommo&&error && <Box role="alert"><Text color="red.500">{error}</Text>{!open && <Button onClick={load}>{copy.retry}</Button>}</Box>}
    {offlineKommo&&!explicit&&rows.length>0&&<Text data-offline-kommo-deals="" fontSize="sm" color="app.muted">{({ru:'Сделки Kommo показаны без синхронизации',az:'Kommo sövdələşmələri sinxronizasiya edilmədən göstərilir',en:'Kommo deals shown without sync'})[language]}</Text>}
    {mode === "kanban" ? <DealKanban rows={filteredRows} catalog={filteredCatalog} hidden={[...hidden,...nativeBoardHidden]} onOpen={click} feed={feed} moveTargets={data?.move_stage_targets || []} moveSources={data?.move_stage_sources || []} completionApproval={loadKommo&&data?.move_stage_completion_requires_approval===true} moveContext={loadKommo?data?.move_context:null}/> : <DealTable key={feed?.bulkScope||"table"} rows={visibleRows} onOpen={click} catalog={filteredCatalog} feed={!!feed} bulkFeed={feed}/>}
    <Dialog.Root finalFocusEl={() => columnTrigger.current} open={open} onOpenChange={e => {if (!columnBusy) setOpen(e.open);}} placement="center" size="sm">
      <Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content bg="app.surface" color="app.ink">
        <Dialog.Header><Dialog.Title>{copy.columns}</Dialog.Title></Dialog.Header>
        <Dialog.Body><Text fontSize="sm" mb="3">{loadKommo||canChooseNative?copy.hint:emptyColumnSettings}</Text>
          {(loadKommo||canChooseNative)&&<Input type="search" size="sm" my="2" value={stageQuery} onChange={event=>setStageQuery(event.target.value)}
            placeholder={language==='ru'?'Найти этап':language==='en'?'Find stage':'Mərhələ axtar'}
            aria-label={language==='ru'?'Найти этап':language==='en'?'Find stage':'Mərhələ axtar'}/>}
          <Stack maxH="55vh" overflowY="auto">
          {settingsGroups.map(({pipeline:primary,pipelines,entries})=>{
            const candidates=pipelines||[primary];
            const editable=candidates.filter(p=>p.can_manage_columns===true||
              (!!p.original_pipeline_id&&(p.can_edit_native_pipeline===true||p.stages.some(stage=>stage.can_edit_stage_layout===true||
                stage.can_rename_stage===true||stage.can_color_stage===true))));
            const q=stageQuery.trim().toLocaleLowerCase();
            const matches=entry=>[primary.name,...(entry.aliases||[entry]).flatMap(alias=>[alias.pipelineRecord.name,alias.stageRecord.name])]
              .some(value=>String(value||'').toLocaleLowerCase().includes(q));
            if(!entries.some(matches))return null;
            return <Box key={String(primary.pipeline_id)} data-pipeline-settings-id={String(primary.original_pipeline_id||primary.pipeline_id)} borderBottomWidth="1px" borderColor="app.line" pb="2">
              <Flex align="center" justify="space-between" gap="2" mb="1">
                <Text fontWeight="600" fontSize="sm">{primary.name}</Text>
                <Flex gap="1" wrap="wrap" justify="flex-end">{editable.map(p=>{
                  const native=Boolean(p.original_pipeline_id);
                  const sourceLabel=candidates.length>1?(native?'BeinOne':'Kommo'):undefined;
                  return <BoardPipelineTools key={p.pipeline_id} tools={native?nativeColumnTools:kommoColumnTools}
                    pipeline={native?{...p,pipeline_id:p.original_pipeline_id}:p} source={native?'native':'kommo'} sourceLabel={sourceLabel}/>;
                })}</Flex>
              </Flex>
              {entries.filter(matches).map(entry=>{
                const {stageRecord:stage,key,appearance}=entry;
                if(terminal.finalOutcome(stage))return <Box key={key} borderRadius="md" px="2" py="1">
                  <SystemFinalStageRow tools={nativeColumnTools} pipeline={{pipeline_id:entry.pipelineRecord.original_pipeline_id}}
                    stage={stage} appearance={appearance} language={language} settingsKey={String(stage.stage_id)}/>
                </Box>;
                const aliases=entry.aliases||[entry];
                const kommoKeys=aliases.filter(x=>!x.pipelineRecord.original_pipeline_id).map(x=>x.key);
                const nativeKeys=aliases.filter(x=>x.pipelineRecord.original_pipeline_id).map(x=>nativeStageKey(x.pipelineRecord,x.stageRecord));
                const checked=!kommoKeys.some(x=>draft.includes(x))&&!nativeKeys.some(x=>nativeDraft.includes(x));
                const apply=(keys,checked)=>previous=>checked?previous.filter(x=>!keys.includes(x)):[...new Set([...previous,...keys])];
                return <Flex key={key} data-stage-settings-row="" data-stage-settings-id={String(stage.stage_id)}
                    align="center" gap="2" justify="space-between" minW="0" borderRadius="md" px="2" py="1">
                  <PermissionCheckbox value={key} label={stage.name} checked={checked} disabled={saving} onChange={(_,next)=>{
                    if(kommoKeys.length)setDraft(apply(kommoKeys,next));
                    if(nativeKeys.length)setNativeDraft(apply(nativeKeys,next));
                  }}/>
                  <Box w="8px" h="8px" flexShrink="0" borderRadius="full" bg={appearance.color} title={appearance.color} data-stage-color-dot=""/>
                </Flex>;
              })}
            </Box>;
          })}
        </Stack>{(error||kommoColumnTools.error||nativeColumnTools.error) && <Text role="alert" color="red.500">{error||kommoColumnTools.error||nativeColumnTools.error}</Text>}</Dialog.Body>
        <Dialog.Footer flexWrap="wrap"><Button variant="outline" disabled={columnBusy} onClick={() => setOpen(false)}>{copy.cancel}</Button>{(loadKommo||canChooseNative)&&<Button colorPalette="brand" loading={saving} disabled={columnBusy&&!saving} onClick={save}>{copy.save}</Button>}</Dialog.Footer>
      </Dialog.Content></Dialog.Positioner></Portal>
    </Dialog.Root>
  </Stack>;
}

function LegacyIntegrationMarketplace() {
  const [profile, setProfile] = useState(null),
    [selected, setSelected] = useState(null),
    [query, setQuery] = useState(""),
    [category, setCategory] = useState("Hamısı"),
    [details, setDetails] = useState({}),
    [error, setError] = useState("");
  const [beinForm, setBeinForm] = useState({
      base_url: "",
      branch_id: "",
      token: "",
    }),
    [busy, setBusy] = useState(""),
    [notice, setNotice] = useState("");
  const load = async () => {
    try {
      const me = await api("/api/platform/me");
      setProfile(me);
      const status = {};
      (me.integrations || []).forEach((row) => {
        const key = row.provider === "chat_ai" ? "openai" : row.provider;
        status[key] = {
          connected: ["connected", "configured"].includes(row.status),
          label: row.status,
          primary: !!row.metadata?.primary,
          base_url: row.account_domain || "",
          branch_id: row.metadata?.branch_id || "",
        };
      });
      status.telegram = {
        connected: !!me.member?.telegram_id,
        label: "connected",
      };
      if (me.member?.role === "owner") {
        const checks = await Promise.allSettled([
          api("/api/platform/linear/settings"),
          api("/api/platform/chat/ai/settings"),
          api("/api/platform/news/telegram/settings"),
          api("/api/platform/integrations/beinsystems"),
        ]);
        if (checks[0].status === "fulfilled")
          status.linear = {
            connected: checks[0].value.status === "connected",
            label: checks[0].value.status,
          };
        if (checks[1].status === "fulfilled")
          status.openai = {
            connected:
              !!checks[1].value.configured && !!checks[1].value.enabled,
            label: checks[1].value.configured ? "configured" : "not_connected",
          };
        if (checks[2].status === "fulfilled")
          status.telegram = {
            connected: true,
            channel: !!checks[2].value.configured,
            label: checks[2].value.configured
              ? "channel_connected"
              : "connected",
          };
        if (checks[3].status === "fulfilled") {
          const value = checks[3].value.integration;
          status.beinsystems = {
            connected: value.status === "connected",
            label: value.status,
            primary: value.primary,
            base_url: value.base_url,
            branch_id: value.branch_id,
            capabilities: value.capabilities,
          };
        }
      }
      if (me.member?.role === 'owner') {
        const scope = new URLSearchParams({expected_tenant_id:me.member.tenant_id, expected_user_id:me.member.telegram_id});
        try {
          const native = await api('/api/platform/integrations/whatsapp?' + scope);
          status.whatsapp = {connected:native.result.channels.some(c=>c.messages_ready), channelCount:native.result.channels.length};
        } catch { status.whatsapp = {connected:false, label:'unavailable'}; }
      }
      setDetails(status);
      return status;
    } catch (e) {
      setError(e.message);
      return {};
    }
  };
  useEffect(() => {
    load();
  }, []);
  const categories = [
    "Hamısı",
    ...new Set(integrationCatalog.map((item) => item.category)),
  ];
  const rows = integrationCatalog.filter(
    (item) =>
      !["tiktok", "instagram"].includes(item.id) &&
      (category === "Hamısı" || item.category === category) &&
      [item.name, item.category, item.description]
        .join(" ")
        .toLocaleLowerCase()
        .includes(query.toLocaleLowerCase()),
  );
  const choose = (item) => {
    setNotice("");
    setError("");
    setSelected(item);
    if (item.id === "beinsystems") {
      const current = details.beinsystems || {};
      setBeinForm({
        base_url: current.base_url || "",
        branch_id: current.branch_id || "",
        token: "",
      });
    }
  };
  const openConfiguration = (item) => {
    setSelected(null);
    if (item.action === "setup") location.href = "/setup";
    else window.tenantOpenSettingsSection?.(item.section || "integrations");
  };
  const beinCommand = async (action, extra = {}) => {
    setBusy(action);
    setError("");
    setNotice("");
    try {
      const result = await api("/api/platform/integrations/beinsystems", {
        method: "POST",
        body: JSON.stringify({ action, ...extra }),
      });
      setNotice(result.message || "Dəyişiklik saxlanıldı.");
      const next = await load();
      const current = next.beinsystems || {};
      setBeinForm((form) => ({
        ...form,
        token: "",
        base_url: current.base_url || form.base_url,
        branch_id: current.branch_id || form.branch_id,
      }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };
  const disconnectBein = async () => {
    if (!confirm("BeinSystems ERP bağlantısı ayrılsın?")) return;
    setBusy("disconnect");
    setError("");
    try {
      await api("/api/platform/integrations/disconnect", {
        method: "POST",
        body: JSON.stringify({ provider: "beinsystems" }),
      });
      setNotice("BeinSystems ERP bağlantısı ayrıldı.");
      await load();
      setBeinForm({ base_url: "", branch_id: "", token: "" });
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };
  if (!profile && !error)
    return (
      <Flex py="16" justify="center">
        <Spinner color="brand.500" />
      </Flex>
    );
  const owner = profile?.member?.role === "owner";
  return (
    <Stack gap="6">
      <Card.Root borderRadius="xl" borderColor="app.line" shadow="xs">
        <Card.Body p={{ base: "4", md: "5" }}>
          <Flex
            direction={{ base: "column", md: "row" }}
            gap="3"
            align={{ md: "center" }}
            justify="space-between"
          >
            <Box>
              <Heading size="md">Tətbiq marketi</Heading>
              <Text mt="1" color="app.muted" fontSize="sm">
                BeinOne imkanlarını şirkətinizə uyğun xidmətlərlə
                genişləndirin.
              </Text>
            </Box>
            <Input
              maxW={{ md: "360px" }}
              bg="app.surface"
              type="search"
              autoComplete="off"
              placeholder="İnteqrasiya axtarın"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </Flex>
          <Flex gap="2" mt="4" overflowX="auto" pb="1">
            {categories.map((item) => (
              <Button
                key={item}
                flex="none"
                size="sm"
                colorPalette="brand"
                variant={category === item ? "solid" : "outline"}
                onClick={() => setCategory(item)}
              >
                {item}
              </Button>
            ))}
          </Flex>
        </Card.Body>
      </Card.Root>
      {error && (
        <Box bg="red.50" color="red.700" p="4" borderRadius="xl">
          {error}
        </Box>
      )}
      <Grid
        templateColumns={{
          base: "1fr",
          md: "repeat(2,minmax(0,1fr))",
          xl: "repeat(3,minmax(0,1fr))",
        }}
        gap="4"
      >
        {rows.map((item) => {
          const state = details[item.id] || {};
          return (
            <Card.Root
              key={item.id}
              borderRadius="xl"
              borderColor="app.line"
              shadow="xs"
              transition=".18s ease"
              _hover={{
                shadow: "md",
                transform: "translateY(-2px)",
                borderColor: "brand.500",
              }}
            >
              <Card.Header pb="3">
                <Flex justify="space-between" gap="3">
                  <Flex gap="3" align="center">
                    <Flex
                      w="12"
                      h="12"
                      borderRadius="xl"
                      align="center"
                      justify="center"
                      bg={item.color}
                      color="white"
                      fontWeight="900"
                    >
                      {item.mark}
                    </Flex>
                    <Box>
                      <Card.Title>{item.name}</Card.Title>
                      <Text color="app.muted" fontSize="xs">
                        {item.category}
                      </Text>
                    </Box>
                  </Flex>
                  <StatusBadge
                    tone={
                      item.pending
                        ? "gray"
                        : state.connected
                          ? "green"
                          : "orange"
                    }
                  >
                    {item.pending
                      ? "Tezliklə"
                      : state.connected
                        ? "Qoşulub"
                        : "Qoşulmayıb"}
                  </StatusBadge>
                </Flex>
              </Card.Header>
              <Card.Body pt="0">
                <Text color="app.muted" fontSize="sm" lineHeight="1.65">
                  {item.description}
                </Text>
                <Flex mt="4" gap="2" wrap="wrap">
                  {item.features.map((feature) => (
                    <Badge
                      key={feature}
                      variant="subtle"
                      borderRadius="full"
                      px="2.5"
                    >
                      {feature}
                    </Badge>
                  ))}
                </Flex>
              </Card.Body>
              <Card.Footer>
                <Button
                  w="full"
                  colorPalette="brand"
                  variant={item.pending ? "outline" : "solid"}
                  disabled={item.pending}
                  onClick={() => choose(item)}
                >
                  {item.pending ? "Gözləmə siyahısı" : "Ətraflı və ayarlar"}
                </Button>
              </Card.Footer>
            </Card.Root>
          );
        })}
      </Grid>
      {!rows.length && <Empty>Axtarışa uyğun inteqrasiya tapılmadı.</Empty>}
      <Dialog.Root
        open={!!selected}
        onOpenChange={(event) => !event.open && setSelected(null)}
        closeOnInteractOutside={false}
        size={{ mdDown: "full", md: "lg" }}
        placement="center"
      >
        <Portal>
          <Dialog.Backdrop />
          <Dialog.Positioner>
            <Dialog.Content borderRadius={{ mdDown: 0, md: "2xl" }}>
              {selected && (
                <>
                  <Dialog.Header borderBottomWidth="1px">
                    <Flex align="center" gap="3">
                      <Flex
                        w="11"
                        h="11"
                        borderRadius="xl"
                        bg={selected.color}
                        color="white"
                        align="center"
                        justify="center"
                        fontWeight="900"
                      >
                        {selected.mark}
                      </Flex>
                      <Box>
                        <Dialog.Title>{selected.name}</Dialog.Title>
                        <Dialog.Description>
                          {selected.category}
                        </Dialog.Description>
                      </Box>
                    </Flex>
                  </Dialog.Header>
                  <Dialog.Body py="5">
                    <Text color="app.ink">{selected.description}</Text>
                    {selected.id === "beinsystems" && owner ? (
                      <Stack mt="5" gap="4">
                        <Box>
                          <Text fontSize="sm" fontWeight="700" mb="1">
                            Production API ünvanı
                          </Text>
                          <Input
                            placeholder="https://erp.example.az/api/v1"
                            value={beinForm.base_url}
                            onChange={(e) =>
                              setBeinForm({
                                ...beinForm,
                                base_url: e.target.value,
                              })
                            }
                          />
                        </Box>
                        <Box>
                          <Text fontSize="sm" fontWeight="700" mb="1">
                            Integration token
                          </Text>
                          <Input
                            type="password"
                            autoComplete="new-password"
                            placeholder={
                              details.beinsystems?.connected
                                ? "Dəyişmək üçün yeni token daxil edin"
                                : "bei_int_..."
                            }
                            value={beinForm.token}
                            onChange={(e) =>
                              setBeinForm({
                                ...beinForm,
                                token: e.target.value,
                              })
                            }
                          />
                          <Text fontSize="xs" color="app.muted" mt="1">
                            Token yalnız serverdə şifrələnmiş saxlanılır və
                            yenidən göstərilmir.
                          </Text>
                        </Box>
                        <Checkbox.Root
                          checked={beinForm.primary}
                          onCheckedChange={(event) =>
                            setBeinForm({
                              ...beinForm,
                              primary: event.checked === true,
                            })
                          }
                          colorPalette="brand"
                        >
                          <Checkbox.HiddenInput />
                          <Checkbox.Control>
                            <Checkbox.Indicator />
                          </Checkbox.Control>
                          <Checkbox.Label>
                            BeinSystems ERP-ni bu şirkət üçün əsas CRM et
                          </Checkbox.Label>
                        </Checkbox.Root>
                        <Box
                          p="3"
                          bg="orange.50"
                          color="orange.800"
                          borderRadius="lg"
                          fontSize="sm"
                        >
                          Sövdələşmə, müştəri, tapşırıq, vərəq və mərhələlər
                          dəstəklənir. Mesaj tarixçəsi və CRM qeydləri rəsmi
                          API-də olmadığı üçün bu kanallar Kommo bağlantısından
                          işləməyə davam edir.
                        </Box>
                        {notice && (
                          <Box
                            p="3"
                            bg="app.raised"
                            color="app.ink"
                            borderColor="app.line"
                            borderWidth="1px"
                            borderRadius="lg"
                          >
                            {notice}
                          </Box>
                        )}
                        {error && (
                          <Box
                            p="3"
                            bg="app.raised"
                            color="app.ink"
                            borderColor="app.line"
                            borderWidth="1px"
                            borderRadius="lg"
                          >
                            {error}
                          </Box>
                        )}
                      </Stack>
                    ) : selected.id === "beinsystems" ? (
                      <Box
                        mt="5"
                        p="3"
                        bg="orange.50"
                        color="orange.800"
                        borderRadius="lg"
                      >
                        Bağlantını yalnız şirkət sahibi idarə edə bilər.
                      </Box>
                    ) : (
                      <Stack mt="5" gap="2">
                        {selected.features.map((feature) => (
                          <Flex key={feature} gap="2" align="center">
                            <Box
                              w="2"
                              h="2"
                              borderRadius="full"
                              bg="brand.500"
                            />
                            <Text>{feature}</Text>
                          </Flex>
                        ))}
                      </Stack>
                    )}
                  </Dialog.Body>
                  <Dialog.Footer borderTopWidth="1px" flexWrap="wrap">
                    <Button variant="outline" onClick={() => setSelected(null)}>
                      Bağla
                    </Button>
                    {selected.id === "beinsystems" && owner ? (
                      <>
                        {details.beinsystems?.connected && (
                          <Button
                            variant="outline"
                            onClick={() => beinCommand("test")}
                            loading={busy === "test"}
                          >
                            Yoxla
                          </Button>
                        )}
                        {details.beinsystems?.connected &&
                          !details.beinsystems?.primary && (
                            <Button
                              variant="outline"
                              colorPalette="brand"
                              onClick={() =>
                                beinCommand("primary", {
                                  provider: "beinsystems",
                                })
                              }
                              loading={busy === "primary"}
                            >
                              Əsas CRM et
                            </Button>
                          )}
                        {details.beinsystems?.connected && (
                          <Button
                            variant="ghost"
                            colorPalette="red"
                            onClick={disconnectBein}
                            loading={busy === "disconnect"}
                          >
                            Ayır
                          </Button>
                        )}
                        <Button
                          colorPalette="brand"
                          onClick={() => beinCommand("connect", {base_url: beinForm.base_url, token: beinForm.token, primary: beinForm.primary})}
                          loading={busy === "connect"}
                          disabled={
                            !beinForm.base_url ||
                            !beinForm.token
                          }
                        >
                          Yoxla və qoş
                        </Button>
                      </>
                    ) : (
                      selected.id !== "beinsystems" && (
                        <Button
                          colorPalette="brand"
                          onClick={() => openConfiguration(selected)}
                        >
                          Ayarları aç
                        </Button>
                      )
                    )}
                  </Dialog.Footer>
                </>
              )}
            </Dialog.Content>
          </Dialog.Positioner>
        </Portal>
      </Dialog.Root>
    </Stack>
  );
}

function IntegrationMarketplace() {
  const [language, setLanguage] = useState(window.tenantI18n?.language || "az");
  const [profile, setProfile] = useState(null);
  const demand = window.tenantViewDemand;
  const [selection, setSelection] = useState(() => demand.integrationCard());
  const [providerAuthGeneration, setProviderAuthGeneration] = useState(0);
  const [active, setActive] = useState(() => document.getElementById("view-integrations")?.classList.contains("active"));
  const tab = selection?.tab || "connection";
  const clearSecrets = () => {
    demand.clearIntegrationSecrets();
    setBeinForm(form => form.token ? {...form, token: ""} : form);
  };
  const close = () => {
    clearSecrets();
    demand.rememberIntegrationCard(null);
    setSelection(null);
  };
  const select = (provider, nextTab) => {
    demand.rememberIntegrationCard(provider, nextTab);
    setSelection({provider, tab: nextTab});
  };
  useEffect(() => {
    const viewChanged = () => {
      const inView = document.getElementById("view-integrations")?.classList.contains("active");
      if (!inView) clearSecrets();
      setActive(inView);
    };
    const reauthorized = () => setProviderAuthGeneration(generation => generation + 1);
    document.addEventListener("tenant-view", viewChanged);
    document.addEventListener("tenant-auth-pending", clearSecrets);
    document.addEventListener("tenant-integration-reauthorized", reauthorized);
    return () => {
      document.removeEventListener("tenant-view", viewChanged);
      document.removeEventListener("tenant-auth-pending", clearSecrets);
      document.removeEventListener("tenant-integration-reauthorized", reauthorized);
    };
  }, []);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("Hamısı");
  const [details, setDetails] = useState({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [beinForm, setBeinForm] = useState({
    base_url: "",
    branch_id: "",
    token: "",
  });
  const owner = ["owner", "admin"].includes(profile?.member?.role);
  useEffect(() => {
    const update = () => setLanguage(window.tenantI18n?.language || "az");
    document.addEventListener("tenant-language", update);
    return () => document.removeEventListener("tenant-language", update);
  }, []);
  useEffect(() => {
    setCategory({ ru: "Все", az: "Hamısı", en: "All" }[language] || "All");
  }, [language]);

  const load = async () => {
    setError("");
    try {
      const me = await api("/api/platform/me");
      setProfile(me);
      const status = {};
      (me.integrations || []).forEach((row) => {
        const key = row.provider === "chat_ai" ? "openai" : row.provider;
        status[key] = {
          connected: ["connected", "configured"].includes(row.status),
          label: row.status,
          base_url: row.account_domain || "",
          branch_id: row.metadata?.branch_id || "",
        };
      });
      status.telegram = {
        connected: !!me.member?.telegram_id,
        label: "connected",
      };
      if (!(me.integrations || []).some(row => row.management_actions) && ["owner", "admin"].includes(me.member?.role)) {
        const checks = await Promise.allSettled([
          api("/api/platform/linear/settings"),
          api("/api/platform/chat/ai/settings"),
          api("/api/platform/news/telegram/settings"),
          api("/api/platform/integrations/beinsystems"),
          api("/api/platform/integrations/connect"),
        ]);
        if (checks[0].status === "fulfilled")
          status.linear = {
            connected: checks[0].value.status === "connected",
            label: checks[0].value.status,
          };
        if (checks[1].status === "fulfilled")
          status.openai = {
            connected: !!checks[1].value.configured,
            label: checks[1].value.configured ? "configured" : "not_connected",
          };
        if (checks[2].status === "fulfilled")
          status.telegram = {
            connected: true,
            channel: !!checks[2].value.configured,
            label: checks[2].value.configured
              ? "channel_connected"
              : "connected",
          };
        if (checks[3].status === "fulfilled") {
          const value = checks[3].value.integration;
          status.beinsystems = {
            connected: value.status === "connected",
            label: value.status,
            base_url: value.base_url,
            branch_id: value.branch_id,
            api_ready: value.api_ready,
            capabilities: value.capabilities,
          };
        }
        if (checks[4].status === "fulfilled")
          status.connect = {
            connected: !!checks[4].value.connected,
            channelCount: (checks[4].value.channels || []).filter(
              (channel) => channel.active,
            ).length,
          };
      }
      setDetails(status);
      return status;
    } catch (e) {
      setError(e.message);
      return {};
    }
  };

  useEffect(() => {
    load();
  }, []);
  const localeCopy = {
    ru: {
      all: "Все",
      market: "Интеграции",
      intro: "Подключения компании в одном месте.",
      search: "Найти интеграцию",
      connected: "Подключено",
      disconnected: "Не подключено",
      manage: "Управлять",
      connect: "Подключить",
      noData: "Нет данных",
      access: "Управление доступно владельцу или администратору компании.",
      close: "Закрыть",
      connection: "Подключение",
      settings: "Настройки",
      kommoOwnerOnly: "Ручное подключение Kommo доступно только владельцу компании.",
      empty: "Интеграции не найдены.",
    },
    az: {
      all: "Hamısı",
      market: "İnteqrasiyalar",
      intro: "Şirkət bağlantılarını bir yerdən idarə edin.",
      search: "İnteqrasiya axtarın",
      connected: "Qoşulub",
      disconnected: "Qoşulmayıb",
      manage: "İdarə et",
      connect: "Qoş",
      noData: "Məlumat yoxdur",
      access:
        "Bu bağlantını yalnız şirkət sahibi və ya administrator idarə edə bilər.",
      close: "Bağla",
      connection: "Qoşulma",
      settings: "Ayarlar",
      kommoOwnerOnly: "Əl ilə Kommo bağlantısı yalnız şirkət sahibinə açıqdır.",
      empty: "İnteqrasiya tapılmadı.",
    },
    en: {
      all: "All",
      market: "Integrations",
      intro: "Manage company connections in one place.",
      search: "Search integrations",
      connected: "Connected",
      disconnected: "Not connected",
      manage: "Manage",
      connect: "Connect",
      noData: "No data",
      access:
        "Only a company owner or administrator can manage this connection.",
      close: "Close",
      connection: "Connection",
      settings: "Settings",
      kommoOwnerOnly: "Manual Kommo connection is available only to the company owner.",
      empty: "No integrations found.",
    },
  };
  const tx = (key) => localeCopy[language]?.[key] || localeCopy.en[key];
  const visibleProviders = new Set((profile?.integrations || []).map((row) => row.provider));
  const hasZernioTikTok = profile?.capabilities?.tiktok_zernio_read?.dialogs === true;
  const moizvonkiConfigured = profile?.member?.role === "owner" && profile?.capabilities?.moizvonki_integration_card === true;
  const moizvonki = moizvonkiCardCopy[language] || moizvonkiCardCopy.en;
  const items = integrationCatalog
    .filter(item => item.id !== "moizvonki" || moizvonkiConfigured)
    .filter(item => item.id !== "instagram" || profile?.capabilities?.instagram_gateway === true)
    .filter((item) => !item.privateProvider || visibleProviders.has(item.id))
    .map((item) => ({
      ...item,
      ...(item.copy?.[language] || item.copy?.en),
    }));
  const selected = active && profile?.member?.active === true && window.tenantPageAllowed?.("integrations") !== false
    ? items.find(item => item.id === selection?.provider) || null : null;
  const setTab = nextTab => { if (selected && tab !== nextTab) { clearSecrets(); select(selected.id, nextTab); } };
  const managementTab = tab === "sync" ? "settings" : tab;
  useEffect(() => {
    if (
      !selected || ["whatsapp", "tiktok", "instagram","moizvonki"].includes(selected.id) ||
      (managementTab !== "settings" && !window.tenantSharedIntegrations?.scoped(profile, selected.id)) ||
      (selected.id === "connect" && !owner && !window.tenantSharedIntegrations?.scoped(profile, selected.id))
    )
      return;
    const detail = {
      provider: selected.id,
      hostId: "integrationSettingsHost",
      open: true,
    };
    const frame = requestAnimationFrame(() =>
      document.dispatchEvent(
        new CustomEvent("tenant-integration-panel", { detail }),
      ),
    );
    return () => {
      cancelAnimationFrame(frame);
      document.dispatchEvent(
        new CustomEvent("tenant-integration-panel", {
          detail: { ...detail, open: false },
        }),
      );
    };
  }, [selected?.id, managementTab, owner]);

  const categories = [
    tx("all"),
    ...new Set(items.map((item) => item.category)),
  ];
  const rows = items.filter(
    (item) =>
      (category === tx("all") || item.category === category) &&
      [item.name, item.category, item.description]
        .join(" ")
        .toLocaleLowerCase()
        .includes(query.toLocaleLowerCase()),
  );
  const choose = (item) => {
    clearSecrets();
    select(item.id, item.id === "connect" || (item.id === "beinsystems_operator" && profile?.member?.role === "owner")
      ? "settings" : "connection");
    setError("");
    setNotice("");
    if (item.id === "beinsystems") {
      const current = details.beinsystems || {};
      setBeinForm({
        base_url: current.base_url || "",
        branch_id: current.branch_id || "",
        token: "",
      });
    }
  };
  const command = async (provider, action, body = {}) => {
    setBusy(action);
    setError("");
    setNotice("");
    try {
      if (provider === "beinsystems") {
        const result = await api("/api/platform/integrations/beinsystems", {
          method: "POST",
          body: JSON.stringify({ action, ...body }),
        });
        setNotice(result.message || "Dəyişiklik saxlanıldı.");
      } else if (provider === "kommo" && action === "test") {
        const result = await api("/api/platform/integrations/kommo/test");
        setNotice(
          `Bağlantı işləyir: ${result.account?.name || "Kommo hesabı"}`,
        );
      } else if (action === "disconnect") {
        await api("/api/platform/integrations/disconnect", {
          method: "POST",
          body: JSON.stringify({ provider }),
        });
        setNotice("Bağlantı ayrıldı.");
      }
      const next = await load();
      if (provider === "beinsystems")
        setBeinForm((form) => ({
          ...form,
          token: "",
          base_url: next.beinsystems?.base_url || form.base_url,
          branch_id: next.beinsystems?.branch_id || form.branch_id,
        }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };
  const connectKommo = () => {
    location.href = "/setup";
  };

  if (!profile && !error)
    return (
      <Flex py="16" justify="center">
        <Spinner color="brand.500" />
      </Flex>
    );
  const state = selected ? details[selected.id] || {} : {};
  return (
    <Stack gap="6">
      <Card.Root
        borderRadius="xl"
        borderColor="app.line"
        shadow="xs"
        overflow="hidden"
        bg="app.surface"
      >
        <Card.Body p={{ base: "5", md: "6" }}>
          <Flex
            direction={{ base: "column", md: "row" }}
            gap="4"
            align={{ md: "center" }}
            justify="space-between"
          >
            <Box>
              <Heading size="lg">{tx("market")}</Heading>
              <Text mt="1" color="app.muted" fontSize="sm">
                {tx("intro")}
              </Text>
            </Box>
            <Input
              maxW={{ md: "360px" }}
              h="10"
              bg="app.surface"
              borderRadius="xl"
              type="search"
              autoComplete="off"
              placeholder={tx("search")}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </Flex>
          <Flex gap="2" mt="5" overflowX="auto" pb="1">
            {categories.map((item) => (
              <Button
                key={item}
                flex="none"
                size="sm"
                borderRadius="full"
                colorPalette="brand"
                variant={category === item ? "solid" : "outline"}
                onClick={() => setCategory(item)}
              >
                {item}
              </Button>
            ))}
          </Flex>
        </Card.Body>
      </Card.Root>
      {error && !selected && (
        <Box bg="red.50" color="red.700" p="4" borderRadius="xl">
          {error}
        </Box>
      )}
      <Grid
        templateColumns={{
          base: "1fr",
          sm: "repeat(2,minmax(0,1fr))",
          lg: "repeat(3,minmax(0,1fr))",
        }}
        gap="4"
      >
        {rows.map((item) => {
          const itemState = item.id === "moizvonki" ? {connected:moizvonkiConfigured} : details[item.id] || {};
          return (
            <Card.Root
              key={item.id}
              minW="0"
              bg="app.surface"
              borderColor="app.line"
              borderRadius="xl"
              shadow="xs"
              overflow="hidden"
              transition="border-color .18s ease, box-shadow .18s ease, transform .18s ease"
              _hover={{
                borderColor: "gray.300",
                shadow: "md",
                transform: "translateY(-2px)",
              }}
            >
              <Card.Body p="3">
                <Flex align="center" gap="3">
                  <IntegrationLogo provider={item.id} size="sm" />
                  <Box minW="0" flex="1">
                    <Text
                      color="app.ink"
                      fontSize="md"
                      fontWeight="650"
                      lineHeight="1.3"
                    >
                      {item.name}
                    </Text>
                    <Text
                      mt="1"
                      color="app.muted"
                      fontSize="sm"
                      lineHeight="1.4"
                      lineClamp="2"
                    >
                      {item.description}
                    </Text>
                  </Box>
                </Flex>
              </Card.Body>
              <Card.Footer
                px="3"
                py="2"
                borderTopWidth="1px"
                borderColor="app.line"
                bg="app.raised"
              >
                <Flex w="full" align="center" justify="space-between" gap="3">
                  <Flex minW="0" align="center" gap="2">
                    <Box
                      w="2"
                      h="2"
                      flex="none"
                      borderRadius="full"
                      bg={itemState.connected ? "green.500" : "orange.400"}
                    />
                    <Text color="app.muted" fontSize="xs" fontWeight="650">
                      {item.id === "moizvonki" ? moizvonki.ready : ["tiktok","instagram"].includes(item.id) ? ({ru:"Источник диалогов",az:"Dialoq mənbəyi",en:"Dialog source"}[language] || "Dialog source") : itemState.connected
                        ? tx("connected")
                        : item.id === "connect" && !owner
                          ? tx("noData")
                          : tx("disconnected")}
                    </Text>
                  </Flex>
                  <Button
                    size="sm"
                    borderRadius="lg"
                    colorPalette="brand"
                    variant={itemState.connected ? "outline" : "solid"}
                    onClick={() => choose(item)}
                  >
                    {item.id === "moizvonki" ? moizvonki.details : item.id === "tiktok"
                      ? ({ru:"Подробнее", az:"Ətraflı", en:"Details"}[language] || "Details")
                      : itemState.connected || ["connect","tiktok","instagram"].includes(item.id)
                      ? tx("manage")
                      : tx("connect")}
                  </Button>
                </Flex>
              </Card.Footer>
            </Card.Root>
          );
        })}
      </Grid>
      {!rows.length && <Empty>{tx("empty")}</Empty>}
      <Dialog.Root
        open={!!selected}
        onOpenChange={(event) => !event.open && active && close()}
        closeOnInteractOutside={false}
        size={{ mdDown: "full", md: "xl" }}
        placement="center"
      >
        <Portal>
          <Dialog.Backdrop />
          <Dialog.Positioner>
            <Dialog.Content
              id="integrationMarketplaceDialog"
              maxH={{ mdDown: "100dvh", md: "88vh" }}
              borderRadius={{ mdDown: 0, md: "3xl" }}
              overflow="hidden"
            >
              {selected && (
                <>
                  <Dialog.Header
                    p={{ base: "5", md: "6" }}
                    bg="app.surface"
                    borderBottomWidth="1px"
                  >
                    <Flex align="center" gap={selected.id === "beinsystems_operator" ? "2" : "4"} minW="0" w="full" flexWrap={selected.id === "beinsystems_operator" ? "wrap" : undefined}>
                      <IntegrationLogo provider={selected.id} size="lg" />
                      <Box flex="1" minW="0">
                        <Dialog.Title color="app.ink">
                          {selected.name}
                        </Dialog.Title>
                        {selected.id !== "beinsystems_operator" && <Dialog.Description color="app.muted">
                          {selected.description}
                        </Dialog.Description>}
                      </Box>
                      {selected.id === "moizvonki" ? <StatusBadge tone="green">{moizvonki.ready}</StatusBadge> : ["tiktok","instagram"].includes(selected.id) ? null : selected.id === "beinsystems_operator" ? <Box id="operatorConnectionStatusHost" minW="0" maxW="full" /> : <StatusBadge tone={state.connected ? "green" : "orange"}>
                        {state.connected
                          ? tx("connected")
                          : selected.id === "connect" && !owner
                            ? tx("noData")
                            : tx("disconnected")}
                      </StatusBadge>}
                    </Flex>
                  </Dialog.Header>
                  {!["connect","whatsapp","tiktok","instagram","moizvonki"].includes(selected.id) && (
                    <Box px={{ base: "5", md: "6" }} pt="4">
                      <Flex
                        className="app-integration-tabs"
                        role="tablist"
                        aria-label={tx("market")}
                      >
                        <Button
                          role="tab"
                          aria-selected={tab === "connection"}
                          variant="ghost"
                          onClick={() => setTab("connection")}
                        >
                          {tx("connection")}
                        </Button>
                        <Button
                          role="tab"
                          aria-selected={tab === "settings"}
                          variant="ghost"
                          onClick={() => setTab("settings")}
                        >
                          {tx("settings")}
                        </Button>
                        {selected.id === "kommo" && <Button role="tab" aria-selected={tab === "sync"} variant="ghost" onClick={() => setTab("sync")}>
                          {({ru:"Синхронизация",az:"Sinxronizasiya",en:"Synchronization"})[window.tenantI18n?.language] || "Sinxronizasiya"}
                        </Button>}
                      </Flex>
                    </Box>
                  )}
                  <Dialog.Body data-kommo-pane={selected.id === "kommo" ? tab : undefined} p={{ base: "5", md: "6" }} overflowY="auto">
                    {selected.id === "moizvonki" ? <Stack gap="3" data-moizvonki-connection><Text>{moizvonki.body}</Text><Text color="app.muted">{moizvonki.mode}</Text></Stack> : selected.id === "instagram" ? <InstagramConnection key={providerAuthGeneration} profile={profile} language={language} api={api}/> : selected.id === "tiktok" ? (
                      <Text role="status" data-tiktok-zernio-status>
                        {hasZernioTikTok
                          ? ({ru:"TikTok подключён через Zernio.", az:"TikTok Zernio vasitəsilə qoşulub.", en:"TikTok is connected through Zernio."}[language] || "TikTok is connected through Zernio.")
                          : ({ru:"Подключение через Zernio недоступно.", az:"Zernio bağlantısı əlçatan deyil.", en:"A Zernio connection is not available."}[language] || "A Zernio connection is not available.")}
                      </Text>
                    ) : <>
                    {selected.id === "whatsapp" ? <WhatsAppIntegration key={providerAuthGeneration} profile={profile} onStatus={connected=>setDetails(d=>({...d,whatsapp:{connected}}))}/> : window.tenantSharedIntegrations?.scoped(profile, selected.id) ? (<Box>{!["connect","beinsystems_operator"].includes(selected.id) && <Text>Şirkətin ortaq bağlantısı · {state.label || "not_connected"}</Text>}{selected.id !== "beinsystems_operator" && !Object.values(window.tenantSharedIntegrations.row(profile, selected.id).management_actions).some(Boolean) && <Text>Yalnız bağlantı statusu görünür.</Text>}<Box id="integrationSettingsHost" className="integration-settings-host" /></Box>) : tab === "connection" && (
                      <Stack gap="4">
                        {!owner && (
                          <Box
                            p="4"
                            bg="app.raised"
                            color="app.ink"
                            borderRadius="xl"
                          >
                            {tx("access")}
                          </Box>
                        )}
                        {selected.id === "beinsystems" && owner && (
                          <>
                            <Box
                              p="4"
                              bg="app.raised"
                              color="app.ink"
                              borderRadius="xl"
                              fontSize="sm"
                            >
Filial və anbar siyahıları ERP-dən avtomatik yüklənir.
                            </Box>
                            <Box>
                              <Text fontSize="sm" fontWeight="700" mb="1">API ünvanı</Text>
                              <Input type="url" value={beinForm.base_url}
                                placeholder="https://erp.example.az/api/v1"
                                onChange={(e) => setBeinForm({...beinForm, base_url:e.target.value})} />
                            </Box>
                            <Box>
                              <Text fontSize="sm" fontWeight="700" mb="1">
                                Integration token
                              </Text>
                              <Input
                                type="password"
                                autoComplete="new-password"
                                placeholder={
                                  state.connected
                                    ? "Tokeni dəyişmək üçün yenisini daxil edin"
                                    : "bei_int_..."
                                }
                                value={beinForm.token}
                                onChange={(e) =>
                                  setBeinForm({
                                    ...beinForm,
                                    token: e.target.value,
                                  })
                                }
                              />
                              <Text fontSize="xs" color="app.muted" mt="1">
                                Token serverdə şifrələnir və heç bir
                                istifadəçiyə geri göstərilmir.
                              </Text>
                            </Box>
                            <Flex gap="2" wrap="wrap">
                              <Button
                                colorPalette="brand"
                                onClick={() =>
                                  command("beinsystems", "connect", {base_url: beinForm.base_url, token: beinForm.token})
                                }
                                loading={busy === "connect"}
                                disabled={!beinForm.base_url || !beinForm.token}
                              >
                                Tokeni qoş
                              </Button>
                              {state.connected && state.api_ready && (
                                <Button
                                  variant="outline"
                                  onClick={() => command("beinsystems", "test")}
                                  loading={busy === "test"}
                                >
                                  Bağlantını yoxla
                                </Button>
                              )}
                              {state.connected && (
                                <Button
                                  colorPalette="red"
                                  variant="ghost"
                                  onClick={() =>
                                    confirm("Bağlantı ayrılsın?") &&
                                    command("beinsystems", "disconnect")
                                  }
                                  loading={busy === "disconnect"}
                                >
                                  Ayır
                                </Button>
                              )}
                            </Flex>
                          </>
                        )}
                        {selected.id === "kommo" && owner && (
                          <>
                            <Box
                              p="4"
                              bg="app.raised"
                              color="app.ink"
                              borderRadius="xl"
                            >
                              <Text fontWeight="600">
                                {state.connected
                                  ? `Kommo qoşulub: ${state.base_url || "hesab"}`
                                  : "Kommo OAuth ilə qoşulmayıb"}
                              </Text>
                              <Text mt="1" color="app.muted" fontSize="sm">
                                OAuth pəncərəsində Kommo hesabını seçərək
                                təhlükəsiz giriş edin.
                              </Text>
                            </Box>
                            <Flex gap="2" wrap="wrap">
                              <Button
                                colorPalette="brand"
                                onClick={connectKommo}
                              >
                                {state.connected
                                  ? "Yenidən qoş"
                                  : "Kommo ilə qoşul"}
                              </Button>
                              {state.connected && (
                                <Button
                                  variant="outline"
                                  onClick={() => command("kommo", "test")}
                                  loading={busy === "test"}
                                >
                                  Yoxla
                                </Button>
                              )}
                              {state.connected && (
                                <Button
                                  colorPalette="red"
                                  variant="ghost"
                                  onClick={() =>
                                    confirm("Kommo bağlantısı ayrılsın?") &&
                                    command("kommo", "disconnect")
                                  }
                                  loading={busy === "disconnect"}
                                >
                                  Ayır
                                </Button>
                              )}
                            </Flex>
                          </>
                        )}
                        {!["beinsystems", "kommo", "connect"].includes(
                          selected.id,
                        ) && (
                          <Box
                            p="4"
                            bg="app.raised"
                            color="app.ink"
                            borderRadius="xl"
                          >
                            <Text fontWeight="600">
                              {state.connected
                                ? tx("connected")
                                : tx("disconnected")}
                            </Text>
                            {owner && (
                              <Button
                                mt="4"
                                colorPalette="brand"
                                onClick={() => setTab("settings")}
                              >
                                {tx("settings")}
                              </Button>
                            )}
                          </Box>
                        )}
                        {notice && (
                          <Box
                            p="3"
                            bg="app.raised"
                            color="app.ink"
                            borderColor="app.line"
                            borderWidth="1px"
                            borderRadius="lg"
                          >
                            {notice}
                          </Box>
                        )}
                        {error && (
                          <Box
                            p="3"
                            bg="app.raised"
                            color="app.ink"
                            borderColor="app.line"
                            borderWidth="1px"
                            borderRadius="lg"
                          >
                            {error}
                          </Box>
                        )}
                      </Stack>
                    )}
                    {managementTab === "settings" && !window.tenantSharedIntegrations?.scoped(profile, selected.id) && (
                      <>
                        {selected.id === "connect" ? (
                          owner ? (
                            <Box
                              id="integrationSettingsHost"
                              className="integration-settings-host"
                            />
                          ) : (
                            <Box
                              p="4"
                              bg="app.raised"
                              color="app.ink"
                              borderRadius="xl"
                            >
                              {tx("access")}
                            </Box>
                          )
                        ) : selected.id === "beinsystems" ? (
                          <Stack gap="3">
                            {selected.features.map((feature) => (
                              <Flex
                                key={feature}
                                gap="3"
                                align="center"
                                p="3"
                                borderWidth="1px"
                                borderRadius="xl"
                              >
                                <Box
                                  w="2.5"
                                  h="2.5"
                                  bg={
                                    state.api_ready ? "brand.500" : "gray.300"
                                  }
                                  borderRadius="full"
                                />
                                <Text>{feature}</Text>
                              </Flex>
                            ))}
                            <Box
                              p="4"
                              bg="app.raised"
                              color="app.ink"
                              borderRadius="xl"
                              fontSize="sm"
                            >
                              {state.api_ready
                                ? "API bağlantısı aktivdir."
                                : "Token qoşulub. BeinSystems API və Webhook-u istifadəyə verdikdən sonra resurs sinxronizasiyası aktivləşdiriləcək."}
                            </Box>
                          </Stack>
                        ) : selected.id === "kommo" ? (
                          <Stack gap="3">
                            <Box hidden={tab === "sync"}>
                            {selected.features.map((feature) => (
                              <Flex
                                key={feature}
                                gap="3"
                                align="center"
                                p="3"
                                borderWidth="1px"
                                borderRadius="xl"
                              >
                                <Box
                                  w="2.5"
                                  h="2.5"
                                  bg="brand.500"
                                  borderRadius="full"
                                />
                                <Text>{feature}</Text>
                              </Flex>
                            ))}
                            {owner && (
                              <Button
                                alignSelf="start"
                                colorPalette="brand"
                                onClick={connectKommo}
                              >
                                Vərəq və mərhələləri seç
                              </Button>
                            )}
                            </Box>
                            {profile?.member?.role === "owner" ? (
                              <Box
                                id="integrationSettingsHost"
                                className="integration-settings-host"
                              />
                            ) : (
                              <Box
                                p="4"
                                bg="app.raised"
                                color="app.ink"
                                borderRadius="xl"
                              >
                                {tx("kommoOwnerOnly")}
                              </Box>
                            )}
                          </Stack>
                        ) : (
                          <Box
                            id="integrationSettingsHost"
                            className="integration-settings-host"
                          />
                        )}
                      </>
                    )}
                    </>}
                  </Dialog.Body>
                  <Dialog.Footer borderTopWidth="1px">
                    <Button variant="outline" onClick={close}>
                      {tx("close")}
                    </Button>
                  </Dialog.Footer>
                </>
              )}
            </Dialog.Content>
          </Dialog.Positioner>
        </Portal>
      </Dialog.Root>
    </Stack>
  );
}

function PermissionCheckbox({ value, label, checked, onChange, disabled }) {
  return (
    <Checkbox.Root
      checked={checked}
      disabled={disabled}
      onCheckedChange={(event) => onChange(value, event.checked === true)}
      colorPalette="brand"
    >
      <Checkbox.HiddenInput />
      <Checkbox.Control>
        <Checkbox.Indicator />
      </Checkbox.Control>
      <Checkbox.Label fontSize="sm">{label}</Checkbox.Label>
    </Checkbox.Root>
  );
}

function MemberDialog({
  member,
  defaults = {},
  open,
  onClose,
  onSaved,
  actorRole = "owner",
}) {
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (open && member)
      setDraft({ ...member, permissions: [...(member.permissions || [])] });
  }, [open, member]);
  if (!draft) return null;
  const roleKeys = Object.keys(defaults).filter(
    (role) =>
      (role !== "owner" || draft.role === "owner") &&
      (actorRole === "owner" || role !== "admin"),
  );
  const changeRole = (role) =>
    setDraft({ ...draft, role, permissions: [...(defaults[role] || [])] });
  const toggle = (key, checked) =>
    setDraft({
      ...draft,
      permissions: checked
        ? [...new Set([...draft.permissions, key])]
        : draft.permissions.filter((item) => item !== key),
    });
  const save = async () => {
    setSaving(true);
    setError("");
    try {
      await api("/api/platform/members", {
        method: "POST",
        body: JSON.stringify({
          action: "upsert",
          telegram_id: draft.telegram_id,
          display_name: draft.display_name,
          role: draft.role,
          permissions: draft.permissions,
        }),
      });
      await onSaved();
      onClose();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(event) => !event.open && onClose()}
      closeOnInteractOutside={false}
      size={{ mdDown: "full", md: "lg" }}
      placement="center"
    >
      <Portal>
        <Dialog.Backdrop />
        <Dialog.Positioner>
          <Dialog.Content
            maxH={{ mdDown: "100dvh", md: "88vh" }}
            borderRadius={{ mdDown: 0, md: "2xl" }}
            overflow="hidden"
          >
            <Dialog.Header borderBottomWidth="1px">
              <Dialog.Title>Əməkdaş hüquqları</Dialog.Title>
            </Dialog.Header>
            <Dialog.Body py="5" overflowY="auto">
              <Stack gap="5">
                <Box>
                  <Text fontSize="sm" fontWeight="700" mb="2">
                    Ad və soyad
                  </Text>
                  <Input
                    value={draft.display_name || ""}
                    onChange={(e) =>
                      setDraft({ ...draft, display_name: e.target.value })
                    }
                  />
                </Box>
                <Box>
                  <Text fontSize="sm" fontWeight="700" mb="2">
                    Əməkdaş növü
                  </Text>
                  <Box
                    as="select"
                    w="full"
                    borderWidth="1px"
                    borderColor="app.line"
                    borderRadius="lg"
                    p="2.5"
                    value={draft.role}
                    disabled={draft.role === "owner"}
                    onChange={(e) => changeRole(e.target.value)}
                  >
                    {roleKeys.map((role) => (
                      <option key={role} value={role}>
                        {roles[role] || role}
                      </option>
                    ))}
                  </Box>
                  <Text fontSize="xs" color="app.muted" mt="2">
                    Növ standart hüquqları seçir. Aşağıda istisnaları ayrıca
                    dəyişə bilərsiniz.
                  </Text>
                </Box>
                <Box>
                  <Text fontSize="sm" fontWeight="700" mb="1">
                    Bölmə hüquqları
                  </Text>
                  <Text fontSize="xs" color="app.muted" mb="3">
                    İşarələnmiş bölmələrdə əməkdaş məlumatları görə və ona
                    verilmiş əməliyyatları yerinə yetirə bilər.
                  </Text>
                  <Grid
                    templateColumns={{ base: "1fr", md: "1fr 1fr" }}
                    gap="3"
                  >
                    {Object.entries(permissionLabels).map(([key, label]) => (
                      <PermissionCheckbox
                        key={key}
                        value={key}
                        label={window.tenantI18n?.t(key) || label}
                        checked={draft.permissions.includes(key)}
                        disabled={draft.role === "owner"}
                        onChange={toggle}
                      />
                    ))}
                  </Grid>
                </Box>
                {error && (
                  <Box bg="app.raised" color="red.500" borderRadius="lg" p="3">
                    {error}
                  </Box>
                )}
              </Stack>
            </Dialog.Body>
            <Dialog.Footer borderTopWidth="1px">
              <Button variant="outline" onClick={onClose}>
                Bağla
              </Button>
              <Button colorPalette="brand" onClick={save} loading={saving}>
                Hüquqları saxla
              </Button>
            </Dialog.Footer>
          </Dialog.Content>
        </Dialog.Positioner>
      </Portal>
    </Dialog.Root>
  );
}

function SettingsHub() {
  const [data, setData] = useState(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState("");
  const [membership, setMembership] = useState(null);
  const [language, setLanguage] = useState(window.tenantI18n?.language || "az");
  const [account, setAccount] = useState({
      first_name: "",
      last_name: "",
      phone: "",
      login: "",
      avatar_url: "",
      email: "",
    }),
    [sessions, setSessions] = useState([]),
    [actionError, setActionError] = useState(""),
    [workspace, setWorkspace] = useState("");
  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const me = await api("/api/platform/me");
      setData(me);
      setMembership(me.member);
      setWorkspace(me.member.tenant_id);
      setAccount(me.account || {});
      try {
        const s = await api("/api/platform/sessions");
        setSessions(s.sessions || []);
      } catch (_e) {}
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    const relabel = () => setLanguage(window.tenantI18n?.language || "az");
    document.addEventListener("tenant-language", relabel);
    return () => document.removeEventListener("tenant-language", relabel);
  }, []);
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    const update = ({ detail }) => {
      if (detail?.member) setMembership(detail.member);
    };
    document.addEventListener("tenant-profile", update);
    return () => document.removeEventListener("tenant-profile", update);
  }, []);
  const accessCopy = ({
    ru: ["Компания", "Роль", "Учётная запись Telegram", "Статус доступа", "Подключена", "Не подключена", "Активен", "Неактивен"],
    az: ["Şirkət", "Rol", "Telegram hesabı", "Giriş vəziyyəti", "Qoşulub", "Qoşulmayıb", "Aktiv", "Aktiv deyil"],
    en: ["Company", "Role", "Telegram account", "Access status", "Connected", "Not connected", "Active", "Inactive"],
  })[language] || ["Company", "Role", "Telegram account", "Access status", "Connected", "Not connected", "Active", "Inactive"];
  const copy = ({
    ru: {
      title: "Личный профиль", description: "Вход через Telegram и email в одной учётной записи.", first: "Имя", last: "Фамилия", phone: "Телефон", login: "Логин", avatar: "Ссылка на аватар HTTPS", emailMissing: "Email не подключён", verified: "подтверждён", save: "Сохранить профиль", addEmail: "Подключить email", emailPrompt: "Введите email", emailSent: "Ссылка для подтверждения email отправлена.", workspace: "Рабочее пространство компании", workspaceDescription: "Выбирайте только среди компаний, к которым у вас есть доступ.", switchWorkspace: "Сменить компанию", sessions: "Активные сеансы", sessionsDescription: "Завершайте сеансы, которыми больше не пользуетесь.", thisDevice: "Это устройство", otherDevice: "Другое устройство", close: "Завершить", noSessions: "Сохранённых сеансов нет.", roles: {owner:"Владелец",admin:"Администратор",manager:"Менеджер",worker:"Сотрудник"}
    },
    en: {
      title: "Personal profile", description: "Telegram and email sign-in can use the same account.", first: "First name", last: "Last name", phone: "Phone", login: "Login", avatar: "Avatar HTTPS URL", emailMissing: "Email is not connected", verified: "verified", save: "Save profile", addEmail: "Connect email", emailPrompt: "Enter your email address", emailSent: "Email verification link sent.", workspace: "Company workspace", workspaceDescription: "Choose only from companies where you are a member.", switchWorkspace: "Switch company", sessions: "Active sessions", sessionsDescription: "End sign-ins you no longer use.", thisDevice: "This device", otherDevice: "Other device", close: "End session", noSessions: "No saved sessions.", roles: {owner:"Owner",admin:"Administrator",manager:"Manager",worker:"Employee"}
    },
    az: {
      title: "Şəxsi hesab", description: "Telegram və email girişi eyni hesabda işləyə bilər.", first: "Ad", last: "Soyad", phone: "Telefon", login: "Login", avatar: "Avatar HTTPS URL", emailMissing: "Email qoşulmayıb", verified: "təsdiqlənib", save: "Profili saxla", addEmail: "Email qoş", emailPrompt: "Email ünvanınızı daxil edin", emailSent: "Email təsdiq keçidi göndərildi.", workspace: "Şirkət iş sahəsi", workspaceDescription: "Seçim yalnız sizin aktiv üzvlükləriniz arasından edilir.", switchWorkspace: "İş sahəsini dəyiş", sessions: "Aktiv sessiyalar", sessionsDescription: "İstifadə edilməyən girişləri bağlayın.", thisDevice: "Bu cihaz", otherDevice: "Digər cihaz", close: "Bağla", noSessions: "Saxlanmış sessiya tapılmadı.", roles: {owner:"Sahib",admin:"Administrator",manager:"Menecer",worker:"İcraçı"}
    }
  })[language] || {title:"Personal profile",description:"",first:"First name",last:"Last name",phone:"Phone",login:"Login",avatar:"Avatar HTTPS URL",emailMissing:"Email is not connected",verified:"verified",save:"Save profile",addEmail:"Connect email",emailPrompt:"Enter your email address",emailSent:"Verification link sent.",workspace:"Company workspace",workspaceDescription:"",switchWorkspace:"Switch company",sessions:"Active sessions",sessionsDescription:"",thisDevice:"This device",otherDevice:"Other device",close:"End session",noSessions:"No saved sessions.",roles:{}};
  if (loading)
    return (
      <Flex py="14" justify="center">
        <Spinner color="brand.500" />
      </Flex>
    );
  if (error)
    return (
      <Box p="4" bg="app.raised" color="red.500" borderRadius="xl">
        {error}
      </Box>
    );
  const revokeSession = async (session) => {
    if (!confirm("Bu sessiyanı bağlamaq istəyirsiniz?")) return;
    try {
      await api("/api/platform/sessions", {
        method: "POST",
        body: JSON.stringify({ session_id: session.id }),
      });
      setSessions((rows) => rows.filter((row) => row.id !== session.id));
    } catch (e) {
      setActionError(e.message);
    }
  };
  const switchWorkspace = async () => {
    if (!workspace || workspace === data.member.tenant_id) return;
    try {
      await api("/api/platform/workspace/switch", {
        method: "POST",
        body: JSON.stringify({ tenant_id: workspace }),
      });
      location.href = "/app";
    } catch (e) {
      setActionError(e.message);
    }
  };
  const member = membership || data.member;
  // The preview omits the authenticated account; that is not a negative
  // connection status for the real email address.
  const localPreview = data.preview === true || (!data.account && ['127.0.0.1','localhost'].includes(location.hostname));
  const previewEmail = ({ru:"В предпросмотре рабочая почта не отображается.",az:"Önizləmədə iş hesabının email ünvanı göstərilmir.",en:"The preview does not show your live account email."})[language];
  const accessValues = [
    [accessCopy[0], member.tenant_name || "—"],
    [accessCopy[2], member.telegram_id == null ? "—" : accessCopy[Number(member.telegram_id) > 0 ? 4 : 5]],
    [copy.login, account.login || "—"],
    ["Email", localPreview ? previewEmail : account.email
      ? account.email + (account.verified ? " · " + copy.verified : "") : copy.emailMissing],
  ];
  return (
    <Stack gap="6" mt="5">
      <Card.Root id="personalProfileCard" borderRadius="xl" borderColor="app.line" shadow="xs">
        <Card.Header>
          <Flex align="flex-start" justify="space-between" gap="3" wrap="wrap">
            <Box minW="0"><Card.Title id="profileName">{copy.title}</Card.Title>
              <Card.Description>{copy.description}</Card.Description></Box>
            <Flex id="profileQuickActions" gap="3" align="flex-end" justify="flex-end" wrap="wrap" minW="0" ms="auto">
              <Box id="profileCurrentCompanyRename" css={{'&:empty':{display:'none'}}}/>
              <Box id="profileInterfaceLanguageControl" css={{'&:empty':{display:'none'}}}/>
            </Flex>
          </Flex>
        </Card.Header>
        <Card.Body>
          <Grid as="dl" id="profileAccessSummary" templateColumns={{ base: "repeat(2, minmax(0, 1fr))", lg: "repeat(4, minmax(0, 1fr))" }} gapX="5" gapY="3" mb="4" pb="4" borderBottomWidth="1px" borderColor="app.line">
            {accessValues.map(([label, value]) => (
              <Box key={label} minW="0">
                <Text as="dt" color="app.muted" fontSize="xs">{label}</Text>
                <Text as="dd" m="0" fontSize="sm" fontWeight="medium" overflowWrap="anywhere">{value}</Text>
              </Box>
            ))}
          </Grid>
          <Flex gap="2" wrap="wrap" minW="0">
            {!localPreview && !account.email && (
              <Button
                variant="outline"
                onClick={async () => {
                  const email = prompt(copy.emailPrompt);
                  if (!email) return;
                  try {
                    await api("/api/platform/auth/email/link/request", {
                      method: "POST",
                      body: JSON.stringify({ email }),
                    });
                    setActionError(copy.emailSent);
                  } catch (e) {
                    setActionError(e.message);
                  }
                }}
              >
              {copy.addEmail}
              </Button>
            )}
          </Flex>
          {actionError && <Text role="status" mt="2" fontSize="sm">{actionError}</Text>}
        </Card.Body>
      </Card.Root>
      {(data.companies || []).length > 1 && (
        <Card.Root borderRadius="xl" borderColor="app.line" shadow="xs">
          <Card.Header>
            <Card.Title>{copy.workspace}</Card.Title>
            <Card.Description>{copy.workspaceDescription}</Card.Description>
          </Card.Header>
          <Card.Body>
            <Flex gap="3" wrap="wrap">
              <Box
                as="select"
                minW={{ base: "full", md: "320px" }}
                borderWidth="1px"
                borderColor="app.line"
                borderRadius="lg"
                p="2.5"
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
              >
                {data.companies.map((company) => (
                  <option key={company.id} value={company.id}>
                    {company.name} · {copy.roles[company.role] || company.role}
                  </option>
                ))}
              </Box>
              <Button variant="outline" onClick={switchWorkspace}>
                {copy.switchWorkspace}
              </Button>
            </Flex>
          </Card.Body>
        </Card.Root>
      )}
      <Card.Root data-profile-active-sessions="" borderRadius="xl" borderColor="app.line" shadow="xs">
        <Card.Header>
          <Card.Title>{copy.sessions}</Card.Title>
          <Card.Description>{copy.sessionsDescription}</Card.Description>
        </Card.Header>
        <Card.Body>
          <Stack gap="2">
            {sessions.map((session) => (
              <Flex
                key={session.id}
                justify="space-between"
                align="center"
                gap="3"
              >
                <Text fontSize="sm">
                  {session.current ? copy.thisDevice : copy.otherDevice} ·{" "}
                  {session.tenant_name} ·{" "}
                  {new Date(session.created_at).toLocaleString()}
                </Text>
                {!session.current && (
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={() => revokeSession(session)}
                  >
                    {copy.close}
                  </Button>
                )}
              </Flex>
            ))}
            {!sessions.length && (
              <Text fontSize="sm" color="app.muted">
                {copy.noSessions}
              </Text>
            )}
          </Stack>

        </Card.Body>
      </Card.Root>
    </Stack>
  );
}

function NotificationPreferencesHub() {
  const [language, setLanguage] = useState(window.tenantI18n?.language || "az");
  useEffect(() => {const relabel=()=>setLanguage(window.tenantI18n?.language||"az");document.addEventListener("tenant-language",relabel);return()=>document.removeEventListener("tenant-language",relabel);},[]);
  const copy = ({ru:{title:"Уведомления",description:"Выберите, где получать уведомления о событиях.",internal:"В кабинете",save:"Сохранить уведомления",retry:"Повторить",empty:"Для вашей роли нет доступных уведомлений.",loadError:"Не удалось загрузить настройки уведомлений.",saveError:"Не удалось сохранить настройки уведомлений."},en:{title:"Notifications",description:"Choose where to receive event notifications.",internal:"In app",save:"Save notifications",retry:"Retry",empty:"No notifications are available for your role.",loadError:"Could not load notification settings.",saveError:"Could not save notification settings."},az:{title:"Bildirişlər",description:"Hadisələr barədə bildirişləri harada alacağınızı seçin.",internal:"Tətbiq daxilində",save:"Bildirişləri saxla",retry:"Yenidən yoxla",empty:"Bu rola uyğun bildiriş yoxdur.",loadError:"Bildiriş ayarları yüklənmədi.",saveError:"Bildiriş ayarları saxlanmadı."}})[language] || {title:"Notifications",description:"",internal:"In app",save:"Save",retry:"Retry",empty:"No notifications",loadError:"Could not load",saveError:"Could not save"};
  const eventNames = {ru:{deal_completion_requested:"Сделка ожидает подтверждения",new_lead:"Новая сделка",incoming_message:"Новое сообщение",task_assigned:"Новая задача",task_overdue:"Просроченная задача",task_approval_requested:"Задача ожидает подтверждения создания",task_completion_requested:"Задача ожидает подтверждения выполнения",task_approval_decided:"Результат подтверждения задачи",hot_order_available:"Новый заказ",hot_order_completion_requested:"Заказ ожидает подтверждения выполнения",hot_order_completion_decided:"Результат подтверждения заказа",linear_done:"Задача Linear завершена",linear_status_changed:"Статус задачи Linear изменён",proactive_risk:"Требуется проверка риска",ai_developer_consultation:"Ответ по консультации разработчика"},en:{deal_completion_requested:"Deal awaiting approval",new_lead:"New deal",incoming_message:"New message",task_assigned:"New task",task_overdue:"Overdue task",task_approval_requested:"Task creation awaiting approval",task_completion_requested:"Task completion awaiting approval",task_approval_decided:"Task approval result",hot_order_available:"New order",hot_order_completion_requested:"Order completion awaiting approval",hot_order_completion_decided:"Order approval result",linear_done:"Linear task completed",linear_status_changed:"Linear task status changed",proactive_risk:"Risk review required",ai_developer_consultation:"Developer consultation reply"}};
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const mounted = useRef(false);
  const requestGeneration = useRef(0);
  const load = async () => {
    const generation = ++requestGeneration.current;
    setLoading(true);
    setError("");
    try {
      const result = await api("/api/platform/notification-preferences");
      if (!mounted.current || generation !== requestGeneration.current) return;
      setData(result);
      window.tenantViewDemand?.clean("#chakra-notification-settings-root");
    } catch (e) {
      if (!mounted.current || generation !== requestGeneration.current) return;
      setError(e.message || copy.loadError);
    } finally {
      if (mounted.current && generation === requestGeneration.current) setLoading(false);
    }
  };
  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      requestGeneration.current += 1;
    };
  }, []);
  const save = async () => {
    if (!data || saving) return;
    const generation = ++requestGeneration.current;
    setSaving(true);
    setError("");
    try {
      const result = await api("/api/platform/notification-preferences", {
        method: "POST",
        body: JSON.stringify({ preferences: data.preferences || {} }),
      });
      if (!mounted.current || generation !== requestGeneration.current) return;
      setData(result);
      window.tenantViewDemand?.clean("#chakra-notification-settings-root");
    } catch (e) {
      if (!mounted.current || generation !== requestGeneration.current) return;
      setError(e.message || copy.saveError);
    } finally {
      if (mounted.current && generation === requestGeneration.current) setSaving(false);
    }
  };
  return (
    <Card.Root className="notification-preferences-card" minW="0" maxW="100%" borderRadius="xl" borderColor="app.line" shadow="xs">
      <Card.Header>
        <Card.Title>{copy.title}</Card.Title>
        <Card.Description>
          {copy.description}
        </Card.Description>
      </Card.Header>
      <Card.Body>
        {loading ? (
          <Flex py="6" justify="center">
            <Spinner color="brand.500" />
          </Flex>
        ) : (
          <Stack gap="3">
            {(data?.events || []).map((event) => (
              <Flex
                key={event.key}
                className="notification-preference-row"
                minW="0"
                justify="space-between"
                align="center"
                gap="3"
                wrap="wrap"
              >
                <Text className="notification-event-label" fontSize="sm">{eventNames[language]?.[event.key] || event.label}</Text>
                <Flex className="notification-channels" gap="4" wrap="wrap" minW="0" maxW="100%">
                  {(data?.channels_available || [])
                    .filter((channel) =>
                      (event.channels || data?.channels_available || []).includes(channel),
                    )
                    .map((channel) => (
                      <PermissionCheckbox
                        key={`${event.key}:${channel}`}
                        value={channel}
                        label={
                          channel === "push"
                            ? "Web Push"
                            : channel === "internal"
                              ? copy.internal
                              : "Telegram"
                        }
                        checked={data?.preferences?.[event.key]?.[channel] === true}
                        disabled={saving}
                        onChange={(key, checked) =>
                          setData((previous) => ({
                            ...previous,
                            preferences: {
                              ...(previous?.preferences || {}),
                              [event.key]: {
                                ...(previous?.preferences?.[event.key] || {}),
                                [key]: checked,
                              },
                            },
                          }))
                        }
                      />
                    ))}
                </Flex>
              </Flex>
            ))}
            {!data?.events?.length && (
              <Text fontSize="sm" color="app.muted">
                {copy.empty}
              </Text>
            )}
            {error && (
              <Text role="alert" color="red.500" fontSize="sm">
                {error}
              </Text>
            )}
            <Flex gap="2" align="center" wrap="wrap">
              <Button
                alignSelf="start"
                colorPalette="brand"
                onClick={save}
                loading={saving}
                disabled={!data || saving}
              >
                {copy.save}
              </Button>
              {error && (
                <Button variant="outline" onClick={() => void load()} disabled={loading || saving}>
                  {copy.retry}
                </Button>
              )}
            </Flex>
          </Stack>
        )}
      </Card.Body>
    </Card.Root>
  );
}

window.tenantChakraCRM = {
  stageStyle,
  renderDealFeed: (rows, onOpen, feed) => mount('dealsList', <DealsView rows={rows} onOpen={onOpen} feed={feed} />),
  renderNativeDeals: (rows, settings = {}) => mount("nativeDealsList", <NativeDealBoard rows={rows} settings={settings} />),
  renderTasks: (rows, settings = {}) => mount(settings.target || "tasksList", <TasksView rows={rows} settings={settings} />),
  renderDeals: (target, rows, customer, onOpen) =>
    mount(
      target,
      <DealsView rows={rows} customer={customer} onOpen={onOpen} />,
    ),
};
mount("aiDashboard", <AIDashboard />);
for (const [view, host, component] of [
  ["profile", "chakra-notification-settings-root", <NotificationPreferencesHub />],
  ["profile", "chakra-settings-root", <SettingsHub />],
  ["integrations", "chakra-integrations-root", <IntegrationMarketplace />],
]) {
  window.tenantViewDemand.watch({
    view, host, editable: host === "chakra-notification-settings-root" ? "#chakra-notification-settings-root" : host === "chakra-settings-root" ? "#chakra-settings-root" : "#integrationMarketplaceDialog",
    excludeEditable: ".integration-modal-panel", preserveProviderDrafts: view === "integrations",
    activate: () => mount(host, component),
    reset: () => {
      if (view === "integrations") window.tenantViewDemand.clearIntegrationSecrets();
      roots.get(host)?.unmount(); roots.delete(host);
    },
  });
}
document.documentElement.dataset.chakraUi = "ready";
document.dispatchEvent(new CustomEvent("tenant-chakra-ready"));

