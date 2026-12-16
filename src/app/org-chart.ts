import { CommonModule } from '@angular/common';
import { Component, ElementRef, HostListener, Input, ViewChild } from '@angular/core';
import { trapDialogFocus } from './dialog-focus';

export interface OrgChartAgent {
  name: string;
  role: string;
  initials: string;
  avatarClass: string;
  accent: string;
  accentRgb: string;
}

@Component({
  selector: 'app-org-chart',
  imports: [CommonModule],
  templateUrl: './org-chart.html',
  styleUrl: './org-chart.css',
})
export class OrgChartComponent {
  @Input() agents: OrgChartAgent[] = [];
  @ViewChild('dialog') private dialog?: ElementRef<HTMLElement>;

  isOpen = false;
  private trigger: HTMLElement | null = null;

  @HostListener('document:keydown', ['$event'])
  handleDialogKeydown(event: KeyboardEvent): void {
    if (!this.isOpen) {
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      this.close();
      return;
    }
    if (event.key === 'Tab') {
      trapDialogFocus(event, this.dialog?.nativeElement);
    }
  }

  open(): void {
    this.trigger = document.activeElement as HTMLElement | null;
    this.isOpen = true;
    setTimeout(() => this.dialog?.nativeElement.focus());
  }

  close(): void {
    this.isOpen = false;
    this.trigger?.focus();
    this.trigger = null;
  }
}
