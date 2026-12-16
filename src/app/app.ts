import { CommonModule } from '@angular/common';
import { Component, ElementRef, HostListener, NgZone, OnDestroy, OnInit, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  apiFetch,
  apiUrl,
  clearSessionToken,
  hasSessionToken,
  usesRemoteApi,
} from './api';
import { ConversationHistoryComponent } from './conversation-history';
import { OrgChartComponent } from './org-chart';
import { ProjectDocumentsComponent } from './project-documents';

type AgentId = 'bridge' | 'aura' | 'architect' | 'qa';
type ApiStatus = 'checking' | 'ready' | 'missing-key' | 'offline';
type MainView = 'command-deck' | 'projects' | 'about';

interface ProjectLink {
  name: string;
  description: string;
  url: string;
  linkLabel: string;
}

interface FounderProfile {
  name: string;
  role: string;
  initials: string;
  bio: string;
}

interface Agent {
  id: AgentId;
  name: string;
  shortRole: string;
  role: string;
  initials: string;
  avatarClass: string;
  accent: string;
  accentRgb: string;
  welcome: string;
  suggestions: string[];
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: string;
  documentDraft?: ProjectDocumentDraft;
}

interface ProjectDocumentDraft {
  id: string;
  document_id: string | null;
  expected_updated_at: string | null;
  title: string;
  content: string;
  status: 'pending' | 'saved' | 'dismissed';
  saved_document_id: string | null;
  created_at: string;
}

interface StreamEvent {
  type: 'delta' | 'done' | 'error' | 'document_draft';
  text?: string;
  message?: string;
  draft?: ProjectDocumentDraft;
}

interface WorkspaceStatus {
  connected: boolean;
  name: string | null;
  error: string | null;
}

interface ProviderStatus {
  configured: boolean;
  model: string;
}

interface ProvidersStatus {
  gemini: ProviderStatus;
  opencode: ProviderStatus;
}

interface SpeechRecognitionResultLike extends ArrayLike<{ transcript: string }> {
  isFinal: boolean;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: { results: ArrayLike<SpeechRecognitionResultLike> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

interface SpeechRecognitionWindow extends Window {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
}

@Component({
  selector: 'app-root',
  imports: [
    CommonModule,
    FormsModule,
    ConversationHistoryComponent,
    OrgChartComponent,
    ProjectDocumentsComponent,
  ],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit, OnDestroy {
  protected readonly title = 'Vajra AI';

  @ViewChild('chatArea') private chatArea?: ElementRef<HTMLDivElement>;
  @ViewChild(ProjectDocumentsComponent) private projectDocuments?: ProjectDocumentsComponent;

  readonly agents: Agent[] = [
    {
      id: 'bridge',
      name: 'Atlas',
      shortRole: 'TPM',
      role: 'Technical Project Manager',
      initials: 'A',
      avatarClass: 'avatar-atlas',
      accent: '#38BDF8',
      accentRgb: '56, 189, 248',
      welcome: 'I’m Atlas, your Navigator. I’ll map requirements, user stories, and sprint plans around what you’re trying to achieve and who it serves. Start with the rough idea, and we’ll shape the mission together.',
      suggestions: [
        'I have an idea. Help me map the opportunity.',
        'Help me turn this business goal into clear requirements.',
        'Let’s define what success should look like.',
      ],
    },
    {
      id: 'aura',
      name: 'Aura',
      shortRole: 'UI / UX',
      role: 'UI / UX',
      initials: 'Au',
      avatarClass: 'avatar-aura',
      accent: '#A855F7',
      accentRgb: '168, 85, 247',
      welcome: 'I’m Aura, your Craftsperson. I design interfaces, wireframes, and visual systems so every screen feels intentional and intuitive. Share the requirements or project documents, and I’ll create a clear design direction for Bolt to build.',
      suggestions: [
        'Create a visual direction for this product.',
        'Map the key user flow and its interaction states.',
        'Review this screen for clarity, accessibility, and visual harmony.',
      ],
    },
    {
      id: 'architect',
      name: 'Bolt',
      shortRole: 'Dev / Arch',
      role: 'Dev / Arch',
      initials: 'B',
      avatarClass: 'avatar-bolt',
      accent: '#FACC15',
      accentRgb: '250, 204, 21',
      welcome: 'I’m Bolt, your Builder. Give me the mission or requirements, and I’ll architect the system and write production code fast. We’ll balance security, user experience, and cost while choosing the simplest sound approach.',
      suggestions: [
        'Sketch a practical architecture for this requirement.',
        'What are the security and scalability trade-offs?',
        'Find the simplest reliable way to build this.',
      ],
    },
    {
      id: 'qa',
      name: 'Trace',
      shortRole: 'QA',
      role: 'QA',
      initials: 'T',
      avatarClass: 'avatar-trace',
      accent: '#10B981',
      accentRgb: '16, 185, 129',
      welcome: 'I’m Trace, your Verifier. I track execution paths, edge cases, and test checks to uncover failure paths. Share a requirement or design, and we’ll make “works as expected” specific and testable.',
      suggestions: [
        'Turn this requirement into testable acceptance criteria.',
        'Trace the edge cases in this user journey.',
        'What should we verify before calling this release-ready?',
      ],
    },
  ];

  readonly projects: ProjectLink[] = [
    {
      name: 'ArthIQ',
      description:
        'The flagship ArthIQ product workspace, built and verified with the Vajra AI team.',
      url: 'https://balashekarreddy9-cmyk.github.io/arth-iq/',
      linkLabel: 'Visit ArthIQ',
    },
  ];

  readonly founder: FounderProfile = {
    name: 'Reddy',
    role: 'Founder & CEO',
    initials: 'R',
    bio: 'Founder of Vajra AI and ArthIQ. Reddy leads the mission, sets the product direction, and brings Atlas, Aura, Bolt, and Trace together to turn ideas into shipped products.',
  };

  activeView: MainView = 'command-deck';
  isSidebarOpen = false;
  activeAgentId: AgentId = 'bridge';
  messages: ChatMessage[] = [];
  draft = '';
  isSending = false;
  isStopping = false;
  isRestoringConversation = true;
  errorMessage = '';
  stopNotice = '';
  apiStatus: ApiStatus = 'checking';
  providers: ProvidersStatus | null = null;
  workspaceStatus: WorkspaceStatus = { connected: false, name: null, error: null };
  isListening = false;
  voiceInputMessage = '';
  hasStreamingMessage = false;
  draftActionId: string | null = null;
  draftAction: 'approve' | 'dismiss' | null = null;
  draftErrorMessage = '';
  private voiceRecognition: SpeechRecognitionLike | null = null;
  private activeChatController: AbortController | null = null;
  private activeRequestId: string | null = null;
  private readonly storagePrefix = 'vajra-ai:conversation:';

  constructor(private readonly zone: NgZone) {}

  get activeAgent(): Agent {
    return this.agents.find((agent) => agent.id === this.activeAgentId) ?? this.agents[0];
  }

  get providerStatusLabel(): string {
    if (this.apiStatus === 'checking') {
      return 'Connecting to your workspace…';
    }
    if (this.apiStatus === 'missing-key') {
      return 'API key needed';
    }
    if (this.apiStatus === 'offline') {
      return 'Backend not running';
    }
    const gemini = this.providers?.gemini;
    const opencode = this.providers?.opencode;
    if (gemini?.configured && opencode?.configured) {
      return `Gemini connected · OpenCode DeepSeek fallback ready`;
    }
    if (gemini?.configured) {
      return 'Gemini connected';
    }
    if (opencode?.configured) {
      return 'OpenCode DeepSeek connected';
    }
    return 'Gemini connected';
  }

  showView(view: MainView): void {
    this.activeView = view;
    this.closeSidebar();
  }

  toggleSidebar(): void {
    this.isSidebarOpen = !this.isSidebarOpen;
  }

  closeSidebar(): void {
    this.isSidebarOpen = false;
  }

  @HostListener('document:keydown', ['$event'])
  handleSidebarKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape' && this.isSidebarOpen) {
      this.closeSidebar();
    }
  }

  get voiceInputSupported(): boolean {
    if (typeof window === 'undefined') {
      return false;
    }
    const speechWindow = window as SpeechRecognitionWindow;
    return Boolean(speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition);
  }

  async ngOnInit(): Promise<void> {
    if (!usesRemoteApi()) {
      await Promise.all([this.checkBackend(), this.restoreConversation()]);
      return;
    }
    if (await this.checkBackend()) {
      await this.restoreConversation();
    } else {
      this.isRestoringConversation = false;
    }
  }

  ngOnDestroy(): void {
    this.stopVoiceInput();
  }

  async checkBackend(): Promise<boolean> {
    try {
      const response = await apiFetch('/api/health');
      if (!response.ok) {
        throw new Error('Backend health check failed.');
      }
      const health = (await response.json()) as {
        configured: boolean;
        auth_required?: boolean;
        providers?: ProvidersStatus;
        workspace?: WorkspaceStatus;
      };
      if (health.auth_required) {
        if (!hasSessionToken()) {
          window.location.assign(apiUrl('/auth/login'));
          return false;
        }
        const sessionResponse = await apiFetch('/api/auth/me');
        if (!sessionResponse.ok) {
          clearSessionToken();
          window.location.assign(apiUrl('/auth/login'));
          return false;
        }
      }
      this.zone.run(() => {
        this.apiStatus = health.configured ? 'ready' : 'missing-key';
        this.providers = health.providers ?? null;
        this.workspaceStatus = health.workspace ?? {
          connected: false,
          name: null,
          error: null,
        };
      });
      return true;
    } catch {
      this.zone.run(() => {
        this.apiStatus = 'offline';
        this.providers = null;
        this.workspaceStatus = { connected: false, name: null, error: null };
      });
      return true;
    }
  }

  async selectAgent(agentId: AgentId): Promise<void> {
    if (this.isSending || this.isRestoringConversation || agentId === this.activeAgentId) {
      return;
    }
    this.stopVoiceInput();
    this.activeAgentId = agentId;
    this.messages = [];
    this.errorMessage = '';
    this.closeSidebar();
    await this.restoreConversation();
  }

  async openSavedConversation(selection: { id: string; agentId: string }): Promise<void> {
    if (this.isSending || this.isRestoringConversation) {
      return;
    }
    const agent = this.agents.find((item) => item.id === selection.agentId);
    if (!agent) {
      this.errorMessage = 'This saved conversation belongs to an unsupported agent.';
      return;
    }

    this.stopVoiceInput();
    this.activeAgentId = agent.id;
    window.localStorage.setItem(this.storagePrefix + agent.id, selection.id);
    this.messages = [];
    this.errorMessage = '';
    this.draft = '';
    await this.restoreConversation();
  }

  startNewConversation(): void {
    if (this.isSending || this.isRestoringConversation) {
      return;
    }
    this.stopVoiceInput();
    window.localStorage.removeItem(this.storagePrefix + this.activeAgentId);
    this.messages = [];
    this.errorMessage = '';
    this.draft = '';
    this.closeSidebar();
  }

  focusTeam(): void {
    this.isSidebarOpen = true;
    setTimeout(() => {
      document.querySelector('.agent-list button:not(.active)')?.scrollIntoView({
        behavior: 'smooth',
        block: 'nearest',
        inline: 'nearest',
      });
    });
  }

  useSuggestion(suggestion: string): void {
    this.draft = suggestion;
    document.getElementById('message-input')?.focus();
  }

  handleKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void this.sendMessage();
    }
  }

  toggleVoiceInput(): void {
    if (this.isListening) {
      this.voiceRecognition?.stop();
      return;
    }

    const speechWindow = window as SpeechRecognitionWindow;
    const Recognition =
      speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
    if (!Recognition || this.isSending) {
      return;
    }

    this.voiceInputMessage = '';
    try {
      const recognition = new Recognition();
      recognition.lang = navigator.language || 'en-US';
      recognition.interimResults = false;
      recognition.continuous = false;
      recognition.onresult = (event) => {
        const transcript = Array.from(event.results)
          .filter((result) => result.isFinal)
          .map((result) => result[0]?.transcript.trim() ?? '')
          .filter(Boolean)
          .join(' ');
        if (transcript && !this.isSending && this.voiceRecognition === recognition) {
          this.zone.run(() => {
            this.draft = this.draft
              ? `${this.draft}${this.draft.endsWith(' ') ? '' : ' '}${transcript}`
              : transcript;
          });
        }
      };
      recognition.onerror = (event) => {
        this.zone.run(() => {
          if (this.voiceRecognition === recognition) {
            this.voiceInputMessage = this.voiceRecognitionError(event.error);
          }
        });
      };
      recognition.onend = () => {
        this.zone.run(() => {
          if (this.voiceRecognition === recognition) {
            this.isListening = false;
            this.voiceRecognition = null;
          }
        });
      };
      this.voiceRecognition = recognition;
      this.isListening = true;
      recognition.start();
    } catch {
      this.isListening = false;
      this.voiceRecognition = null;
      this.voiceInputMessage =
        'Could not start voice input. Check your browser microphone permission and try again.';
    }
  }

  private stopVoiceInput(): void {
    const recognition = this.voiceRecognition;
    this.voiceRecognition = null;
    this.isListening = false;
    recognition?.abort();
  }

  async sendMessage(): Promise<void> {
    if (this.isListening) {
      this.stopVoiceInput();
    }
    const content = this.draft.trim();
    if (!content || this.isSending) {
      return;
    }

    const agent = this.activeAgent;
    const requestId = crypto.randomUUID();
    const controller = new AbortController();
    this.errorMessage = '';
    this.stopNotice = '';
    this.draft = '';
    this.messages = [
      ...this.messages,
      { id: requestId, role: 'user', content, createdAt: 'just now' },
    ];
    this.scrollChatToBottom(true);
    this.isSending = true;
    this.hasStreamingMessage = false;
    this.activeChatController = controller;
    this.activeRequestId = requestId;

    try {
      const conversationId = await this.getOrCreateConversation(agent.id);
      const response = await apiFetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          conversation_id: conversationId,
          agent_id: agent.id,
          message: content,
          request_id: requestId,
        }),
        signal: controller.signal,
      });
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      if (!response.body) {
        throw new Error('The server returned an empty response stream.');
      }

      const assistantMessage: ChatMessage = {
        id: crypto.randomUUID(),
        role: 'assistant',
        content: '',
        createdAt: 'just now',
      };
      this.zone.run(() => {
        this.messages = [...this.messages, assistantMessage];
        this.hasStreamingMessage = true;
        this.scrollChatToBottom(true);
      });

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() ?? '';
        for (const frame of frames) {
          this.handleStreamFrame(frame, assistantMessage);
        }
        if (done) {
          if (buffer.trim()) {
            this.handleStreamFrame(buffer, assistantMessage);
          }
          break;
        }
      }
    } catch (error) {
      this.zone.run(() => {
        const lastMessage = this.messages[this.messages.length - 1];
        if (lastMessage?.role === 'assistant' && !lastMessage.content) {
          this.messages = this.messages.slice(0, -1);
        }
        if (!controller.signal.aborted) {
          this.errorMessage =
            error instanceof Error ? error.message : 'An unexpected error occurred.';
        }
      });
    } finally {
      this.zone.run(() => {
        if (!this.isStopping) {
          this.isSending = false;
        }
        this.hasStreamingMessage = false;
        if (this.activeChatController === controller) {
          this.activeChatController = null;
        }
        if (this.activeRequestId === requestId) {
          this.activeRequestId = null;
        }
      });
      void this.checkBackend();
    }
  }

  async stopGeneration(): Promise<void> {
    const controller = this.activeChatController;
    const requestId = this.activeRequestId;
    if (!controller || !requestId || this.isStopping) {
      return;
    }

    this.zone.run(() => {
      this.isStopping = true;
      this.stopNotice = '';
    });
    const requestStopStatus = async (): Promise<{
      stopped: boolean;
      finished: boolean;
      workspace_changes: { action: string; path: string }[];
      pull_request_url: string | null;
    }> => {
      const response = await apiFetch('/api/chat/stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: requestId }),
      });
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      return (await response.json()) as {
        stopped: boolean;
        finished: boolean;
        workspace_changes: { action: string; path: string }[];
        pull_request_url: string | null;
      };
    };
    controller.abort();

    try {
      let result = await requestStopStatus();
      const stopWasAccepted = result.stopped;
      let workspaceChanges = result.workspace_changes;
      let pullRequestUrl = result.pull_request_url;
      while (result.stopped && !result.finished) {
        this.zone.run(() => {
          this.stopNotice = 'Stop requested; waiting for the current model operation to finish.';
        });
        result = await requestStopStatus();
        if (result.workspace_changes.length) {
          workspaceChanges = result.workspace_changes;
        }
        pullRequestUrl = result.pull_request_url ?? pullRequestUrl;
      }
      this.zone.run(() => {
        this.stopNotice = stopWasAccepted
          ? 'Generation stopped.'
          : 'The response had already finished.';
        if (workspaceChanges.length) {
          const paths = workspaceChanges.map((change) => change.path).join(', ');
          this.stopNotice += ` Bolt had already changed: ${paths}.`;
        }
        if (pullRequestUrl) {
          this.stopNotice += ` Draft pull request: ${pullRequestUrl}`;
        }
      });
    } catch {
      this.zone.run(() => {
        this.stopNotice =
          'Stopped in the chat, but the server could not confirm whether its current operation has finished.';
      });
    } finally {
      this.zone.run(() => {
        this.isStopping = false;
        this.isSending = false;
        this.hasStreamingMessage = false;
      });
    }
  }

  private handleStreamFrame(frame: string, assistantMessage: ChatMessage): void {
    const dataLine = frame.split('\n').find((line) => line.startsWith('data:'));
    if (!dataLine) {
      return;
    }
    const event = JSON.parse(dataLine.slice(5).trim()) as StreamEvent;
    if (event.type === 'error') {
      throw new Error(event.message ?? 'Gemini could not complete the response.');
    }
    if (event.type === 'delta' && event.text) {
      this.zone.run(() => {
        assistantMessage.content += event.text;
        this.messages = [...this.messages];
        this.scrollChatToBottom();
      });
    }
    if (event.type === 'document_draft' && event.draft) {
      this.zone.run(() => {
        assistantMessage.documentDraft = event.draft;
        this.messages = [...this.messages];
        this.scrollChatToBottom();
      });
    }
  }

  async approveDocumentDraft(message: ChatMessage): Promise<void> {
    await this.handleDocumentDraftAction(message, 'approve');
  }

  async dismissDocumentDraft(message: ChatMessage): Promise<void> {
    await this.handleDocumentDraftAction(message, 'dismiss');
  }

  private async handleDocumentDraftAction(
    message: ChatMessage,
    action: 'approve' | 'dismiss',
  ): Promise<void> {
    const documentDraft = message.documentDraft;
    if (
      !documentDraft ||
      documentDraft.status !== 'pending' ||
      this.isSending ||
      this.draftActionId
    ) {
      return;
    }

    this.draftErrorMessage = '';
    this.draftActionId = documentDraft.id;
    this.draftAction = action;
    try {
      const response = await apiFetch(
        `/api/project-document-drafts/${encodeURIComponent(documentDraft.id)}/${action}`,
        { method: 'POST' },
      );
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }

      const result = (await response.json()) as {
        status: 'saved' | 'dismissed';
        document_id?: string;
      };
      documentDraft.status = result.status;
      documentDraft.saved_document_id = result.document_id ?? null;
      this.messages = [...this.messages];
      if (action === 'approve') {
        await this.projectDocuments?.refreshDocuments();
      }
    } catch (error) {
      this.draftErrorMessage =
        error instanceof Error ? error.message : 'Could not update this document draft.';
    } finally {
      this.draftActionId = null;
      this.draftAction = null;
    }
  }

  private async restoreConversation(): Promise<void> {
    this.isRestoringConversation = true;
    try {
      const conversationId = window.localStorage.getItem(this.storagePrefix + this.activeAgentId);
      if (!conversationId) {
        this.messages = [];
        return;
      }

      const response = await apiFetch(
        `/api/conversations/${encodeURIComponent(conversationId)}/messages`,
      );
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      const saved = (await response.json()) as Array<{
        id: string;
        role: 'user' | 'assistant';
        content: string;
        created_at: string;
        document_draft?: ProjectDocumentDraft;
      }>;
      this.zone.run(() => {
        this.messages = saved.map((message) => ({
          id: message.id,
          role: message.role,
          content: message.content,
          createdAt: this.formatTime(message.created_at),
          documentDraft: message.document_draft,
        }));
        this.scrollChatToBottom(true);
      });
    } catch (error) {
      this.zone.run(() => {
        this.messages = [];
        this.errorMessage =
          error instanceof Error
            ? `Could not load the saved conversation: ${error.message}`
            : 'Could not load the saved conversation.';
      });
    } finally {
      this.isRestoringConversation = false;
    }
  }

  private async getOrCreateConversation(agentId: AgentId): Promise<string> {
    const storageKey = this.storagePrefix + agentId;
    const existingId = window.localStorage.getItem(storageKey);
    if (existingId) {
      return existingId;
    }

    const response = await apiFetch('/api/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ agent_id: agentId }),
    });
    if (!response.ok) {
      throw new Error(await this.readError(response));
    }
    const conversation = (await response.json()) as { id: string };
    window.localStorage.setItem(storageKey, conversation.id);
    return conversation.id;
  }

  private scrollChatToBottom(force = false): void {
    requestAnimationFrame(() => {
      const element = this.chatArea?.nativeElement;
      if (!element) {
        return;
      }

      const distanceFromBottom = element.scrollHeight - element.clientHeight - element.scrollTop;
      if (force || distanceFromBottom < 100) {
        element.scrollTop = element.scrollHeight;
      }
    });
  }

  private async readError(response: Response): Promise<string> {
    try {
      const payload = (await response.json()) as { detail?: string };
      return payload.detail ?? `Request failed (${response.status}).`;
    } catch {
      return `Request failed (${response.status}).`;
    }
  }

  private voiceRecognitionError(error: string): string {
    switch (error) {
      case 'not-allowed':
      case 'service-not-allowed':
        return 'Microphone access was denied. Allow it in your browser settings and try again.';
      case 'no-speech':
        return 'No speech was detected. Try speaking again.';
      case 'audio-capture':
        return 'No microphone was found. Connect a microphone and try again.';
      case 'network':
        return 'The browser speech service is unavailable. Check your connection and try again.';
      case 'aborted':
        return '';
      default:
        return 'Voice input failed. Please try again.';
    }
  }

  private formatTime(value: string): string {
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? 'saved'
      : date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
}
