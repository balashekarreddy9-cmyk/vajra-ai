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

  it('should show Stop while generating and keep voice input as a disabled placeholder', () => {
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
    expect(micButton?.getAttribute('aria-label')).toBe('Voice input coming soon');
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
