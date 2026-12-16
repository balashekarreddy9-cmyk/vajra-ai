import { TestBed } from '@angular/core/testing';
import { App } from './app';

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
    }).compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('should render Vajra AI product messaging', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.textContent).toContain('VAJRA AI');
    expect(compiled.querySelector('h1')?.textContent).toContain(
      'Ready to strike, Reddy?Drop an idea and let Atlas, Aura, Bolt, and Trace bring it to life.',
    );
    expect(compiled.querySelector('.human-seat')?.textContent).toContain('Founder');
    expect(compiled.querySelector('.agent-role')?.textContent).toBe('TPM');
  });

  it('should disable voice input while generating', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    app.isSending = true;
    fixture.detectChanges();

    const compiled = fixture.nativeElement as HTMLElement;
    const stopButton = compiled.querySelector<HTMLButtonElement>('.stop-button');
    const micButton = compiled.querySelector<HTMLButtonElement>('.mic-button');
    expect(stopButton?.getAttribute('aria-label')).toBe('Stop generation');
    expect(stopButton?.querySelector('.stop-square')).toBeTruthy();
    expect(micButton?.disabled).toBe(true);
  });

  it('should append recognized speech to the message draft', () => {
    class FakeSpeechRecognition {
      static instances: FakeSpeechRecognition[] = [];
      lang = '';
      interimResults = true;
      continuous = true;
      onresult:
        | ((event: {
            results: ArrayLike<{
              isFinal: boolean;
              length: number;
              0: { transcript: string };
            }>;
          }) => void)
        | null = null;
      onerror: ((event: { error: string }) => void) | null = null;
      onend: (() => void) | null = null;

      constructor() {
        FakeSpeechRecognition.instances.push(this);
      }

      start(): void {}
      stop(): void {}
      abort(): void {}
    }

    const descriptor = Object.getOwnPropertyDescriptor(window, 'SpeechRecognition');
    Object.defineProperty(window, 'SpeechRecognition', {
      configurable: true,
      value: FakeSpeechRecognition,
    });

    try {
      const fixture = TestBed.createComponent(App);
      const app = fixture.componentInstance;
      app.draft = 'Please';
      fixture.detectChanges();

      const compiled = fixture.nativeElement as HTMLElement;
      const micButton = compiled.querySelector<HTMLButtonElement>('.mic-button');
      expect(micButton?.disabled).toBe(false);
      micButton?.click();

      const recognition = FakeSpeechRecognition.instances[0];
      expect(recognition.lang).toBe(navigator.language || 'en-US');
      expect(recognition.interimResults).toBe(false);
      recognition.onresult?.({
        results: [{ 0: { transcript: ' review this' }, length: 1, isFinal: true }],
      });
      fixture.detectChanges();

      expect(app.draft).toBe('Please review this');
      fixture.destroy();
    } finally {
      if (descriptor) {
        Object.defineProperty(window, 'SpeechRecognition', descriptor);
      } else {
        delete (window as Window & { SpeechRecognition?: unknown }).SpeechRecognition;
      }
    }
  });

  it('should show Atlas document drafts for explicit review', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    fixture.detectChanges();
    app.messages = [
      {
        id: 'atlas-message',
        role: 'assistant',
        content: 'I prepared a draft for review.',
        createdAt: 'just now',
        documentDraft: {
          id: 'draft-id',
          document_id: null,
          expected_updated_at: null,
          title: 'Product brief',
          content: 'Confirmed: build a web experience.',
          status: 'pending',
          saved_document_id: null,
          created_at: '2026-02-01T00:00:00+00:00',
        },
      },
    ];
    fixture.detectChanges();

    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.document-draft')?.textContent).toContain('Product brief');
    expect(compiled.querySelector('.document-draft-content')?.textContent).toContain(
      'Confirmed: build a web experience.',
    );
    expect(compiled.textContent).toContain('Approve & save');
    expect(compiled.textContent).toContain('Dismiss');
  });

  it('should show the ArthIQ project link in the projects view', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    fixture.detectChanges();
    app.showView('projects');
    fixture.detectChanges();

    const compiled = fixture.nativeElement as HTMLElement;
    const link = compiled.querySelector<HTMLAnchorElement>('.project-link');
    expect(compiled.querySelector('.project-card')?.textContent).toContain('ArthIQ');
    expect(link?.href).toBe('https://balashekarreddy9-cmyk.github.io/arth-iq/');
    expect(link?.target).toBe('_blank');
    expect(compiled.querySelector('.conversation')).toBeNull();
  });

  it('should show the founder and team in the about view', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    fixture.detectChanges();
    app.showView('about');
    fixture.detectChanges();

    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.founder-card')?.textContent).toContain('Reddy');
    expect(compiled.querySelector('.founder-card')?.textContent).toContain('Founder & CEO');
    expect(compiled.querySelectorAll('.team-card').length).toBe(4);
    expect(compiled.textContent).toContain('Atlas');
    expect(compiled.textContent).toContain('Aura');
    expect(compiled.textContent).toContain('Bolt');
    expect(compiled.textContent).toContain('Trace');
  });

  it('should toggle the mobile navigation drawer and close it after picking a view', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const toggle = compiled.querySelector<HTMLButtonElement>('.menu-toggle');
    expect(toggle).toBeTruthy();
    expect(app.isSidebarOpen).toBe(false);

    toggle?.click();
    fixture.detectChanges();
    expect(app.isSidebarOpen).toBe(true);
    expect(compiled.querySelector('.app-shell')?.classList.contains('sidebar-open')).toBe(true);
    expect(toggle?.getAttribute('aria-expanded')).toBe('true');

    app.showView('projects');
    fixture.detectChanges();
    expect(app.isSidebarOpen).toBe(false);
    expect(compiled.querySelector('.app-shell')?.classList.contains('sidebar-open')).toBe(false);

    app.toggleSidebar();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    fixture.detectChanges();
    expect(app.isSidebarOpen).toBe(false);
  });

  it('should show the connected repository when Bolt is active', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    fixture.detectChanges();
    app.activeAgentId = 'architect';
    app.workspaceStatus = { connected: true, name: 'arth-iq', error: null };
    fixture.detectChanges();

    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.workspace-connection')?.textContent).toContain(
      'arth-iq repository connected to Bolt',
    );
  });
});
