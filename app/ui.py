"""Local registration and batch cheer UI. Playwright stays on its worker."""
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox

import customtkinter as ctk
from . import __version__

from .browser import reset_profile
from .campaigns import CampaignService, read_links_file
from .config import Config
from .models import ManualAction, RunnerEvent, RunSummary
from .runner import Runner

BACKGROUND = '#F5F6F7'
INK = '#202824'
MUTED = '#535E58'
ACCENT = '#235C43'


class TogetherApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f'같이가치 기부 도우미 v{__version__}')
        self.geometry('780x780')
        self.minsize(720, 740)
        self.configure(fg_color=BACKGROUND)
        self._events: Queue = Queue()
        self._actions: Queue = Queue()
        self._worker: Thread | None = None
        self._runner: Runner | None = None
        self._closing = False
        self._prompt_id = 0
        self._active_prompt = None
        self._pending = False
        self._had_error = False
        self._run_busy = False
        self._prompt_kind = None
        self._direct_batch_start = False
        self._batch_active = False
        self._font = ('Malgun Gothic', 14)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        heading = ctk.CTkFrame(self, fg_color='transparent')
        heading.grid(row=0, column=0, sticky='ew', padx=28, pady=(26, 12))
        self._label(heading, '같이가치 기부 도우미', 25, 'bold').pack(anchor='w')
        self._label(heading, '로그인하고 목록을 불러온 뒤, 일괄 응원으로 진행하세요.', color=MUTED).pack(anchor='w', pady=(6, 0))

        notice = ctk.CTkFrame(self, fg_color='#E8EEEA', corner_radius=12)
        notice.grid(row=1, column=0, sticky='ew', padx=28, pady=(0, 16))
        self._label(notice, '무료 하트 일괄 응원 · 공식 자동화 허용 여부는 미확인', 14, 'bold').pack(anchor='w', padx=16, pady=(12, 3))
        self.auth_label = self._label(notice, '로그인 확인 전 · 로그인 완료를 감지하면 목록을 자동 등록합니다.', 12, color=MUTED)
        self.auth_label.pack(anchor='w', padx=16, pady=(0, 12))

        input_header = ctk.CTkFrame(self, fg_color='transparent')
        input_header.grid(row=2, column=0, sticky='ew', padx=28, pady=(0, 6))
        self.list_label = self._label(input_header, '모금함 목록', 15, 'bold')
        self.list_label.pack(side='left')
        self._label(input_header, '로그인 후 자동 등록 · 주소 입력도 가능', 12, color=MUTED).pack(side='left', padx=12)
        self.file_button = self._button(input_header, '텍스트 파일 불러오기', self._load_file, secondary=True, width=150)
        self.file_button.pack(side='right')

        self.links = ctk.CTkTextbox(self, font=self._font, fg_color='white', text_color=INK,
                                    border_width=1, border_color='#B5BDB8', corner_radius=8, height=160)
        self.links.grid(row=3, column=0, sticky='nsew', padx=28)
        self.links.bind('<KeyRelease>', self._update_batch_button)

        launch = ctk.CTkFrame(self, fg_color='transparent')
        launch.grid(row=4, column=0, sticky='ew', padx=28, pady=14)
        launch.grid_columnconfigure((0, 1), weight=1)
        self.login_button = self._button(launch, '로그인 후 목록 자동 등록', lambda: self._start(login=True), secondary=True)
        self.login_button.grid(row=0, column=0, sticky='ew', padx=(0, 8))
        self.start_button = self._button(launch, '일괄 응원', self._start_batch)
        self.start_button.grid(row=0, column=1, sticky='ew')

        status = ctk.CTkFrame(self, fg_color='white', corner_radius=12)
        status.grid(row=5, column=0, sticky='ew', padx=28, pady=(0, 14))
        self.state_label = self._label(status, '대기 중', 15, 'bold')
        self.state_label.pack(anchor='w', padx=16, pady=(14, 4))
        self.detail_label = self._label(status, '로그인 후 목록 자동 등록을 누르세요. 로그인하면 모금함 목록을 자동으로 채웁니다.', 12, color=MUTED)
        self.detail_label.configure(wraplength=650, justify='left')
        self.detail_label.pack(anchor='w', padx=16)
        self.current_label = self._label(status, '현재 모금함: 없음', 12, color=MUTED)
        self.current_label.configure(wraplength=640, justify='left')
        self.current_label.pack(anchor='w', padx=16, pady=(8, 4))
        self.count_label = self._label(status, self._counts(RunSummary()), 12)
        self.count_label.pack(anchor='w', padx=16, pady=(0, 14))

        actions = ctk.CTkFrame(self, fg_color='transparent')
        actions.grid(row=6, column=0, sticky='ew', padx=28, pady=(0, 10))
        actions.grid_columnconfigure(0, weight=1)
        self.next_button = self._button(actions, '확인 / 다음 모금함', lambda: self._reply(ManualAction.NEXT))
        self.next_button.grid(row=0, column=0, sticky='ew', padx=(0, 8))
        self.stop_button = self._button(actions, '중지', self._stop, secondary=True, width=100)
        self.stop_button.grid(row=0, column=1)
        self.restricted_button = self._button(self, '제한 / 로그인 문제로 중단', self._report_restriction, secondary=True)
        self.restricted_button.grid(row=7, column=0, sticky='ew', padx=28, pady=(0, 14))

        footer = ctk.CTkFrame(self, fg_color='transparent')
        footer.grid(row=8, column=0, sticky='ew', padx=28, pady=(0, 22))
        self._label(footer, '완료 화면을 확인한 응원만 집계하며 기부금·과거 기록은 저장하지 않습니다.', 11, color=MUTED).pack(side='left')
        self.reset_button = self._button(footer, '프로필 초기화', self._reset, secondary=True, width=120)
        self.reset_button.pack(side='right')

        self._idle()
        self.protocol('WM_DELETE_WINDOW', self._close)
        self.after(80, self._poll)

    def _label(self, parent, text, size=14, weight='normal', color=INK):
        return ctk.CTkLabel(parent, text=text, text_color=color, font=('Malgun Gothic', size, weight), anchor='w')

    def _button(self, parent, text, command, secondary=False, width=140):
        return ctk.CTkButton(parent, text=text, command=command, font=self._font,
                             width=width, height=38, corner_radius=7,
                             fg_color='#E4E9E6' if secondary else ACCENT,
                             hover_color='#CFD9D2' if secondary else '#184630',
                             text_color=INK if secondary else 'white',
                             text_color_disabled='#58655D')

    @staticmethod
    def _counts(summary):
        return (f'입력 {summary.total}  ·  열기 {summary.opened}  ·  성공 확인 {summary.confirmed}  ·  '
                f'건너뜀 {summary.skipped}  ·  확인 불가 {summary.unknown}  ·  실패 {summary.failed}  ·  취소 {summary.cancelled}')

    def _idle(self):
        self._run_busy = False
        for widget in (self.start_button, self.login_button, self.file_button, self.reset_button):
            widget.configure(state='normal')
        self.links.configure(state='normal')
        for widget in (self.next_button, self.stop_button, self.restricted_button):
            widget.configure(state='disabled')
        self._active_prompt = None
        self._prompt_kind = None
        self.next_button.configure(text='확인 / 다음 모금함')
        self.start_button.configure(text='일괄 응원')
        self._update_batch_button()

    def _update_batch_button(self, _event=None):
        enabled = bool(self.links.get('1.0', 'end').strip()) and not self._run_busy
        if self._active_prompt is not None and self._prompt_kind == 'review' and not self._pending:
            enabled = True
        self.start_button.configure(state='normal' if enabled else 'disabled')

    def _busy(self):
        self._run_busy = True
        for widget in (self.start_button, self.login_button, self.file_button, self.reset_button):
            widget.configure(state='disabled')
        self.links.configure(state='disabled')
        self.stop_button.configure(state='normal')
        self.restricted_button.configure(state='normal')

    def _load_file(self):
        path = filedialog.askopenfilename(parent=self, title='모금함 링크 파일', filetypes=[('텍스트 파일', '*.txt'), ('모든 파일', '*.*')])
        if not path:
            return
        try:
            values = read_links_file(path)
            CampaignService.from_urls(values)
        except Exception:
            messagebox.showerror('파일 확인 필요', 'UTF-8 텍스트와 공식 모금함 URL인지 확인하세요. 한 번에 최대 50개를 입력할 수 있습니다.', parent=self)
            return
        self.links.delete('1.0', 'end')
        self.links.insert('1.0', '\n'.join(values))
        self._update_batch_button()

    def _start_batch(self):
        if self._active_prompt is not None and self._prompt_kind == 'review':
            self._reply(ManualAction.BATCH)
            return
        if not self._worker or not self._worker.is_alive():
            self._start(batch=True)

    def _start(self, login=False, batch=False):
        if self._worker and self._worker.is_alive():
            return
        try:
            values = [] if login else [s.strip() for s in self.links.get('1.0', 'end').splitlines() if s.strip()]
            campaigns = CampaignService.from_urls(values)
        except Exception:
            messagebox.showerror('주소 확인 필요', '공식 HTTPS 모금함 주소를 한 줄에 하나씩 입력하세요. ? 또는 # 뒤의 내용은 제거하세요. 최대 50개까지 열 수 있습니다.', parent=self)
            return
        if not login and not campaigns:
            self.state_label.configure(text='모금함 주소를 입력하세요')
            self.detail_label.configure(text='로그인 후 목록 자동 등록으로 목록을 불러오거나 공식 주소를 직접 입력하세요.')
            self.links.focus_set()
            return
        self._busy()
        self._had_error = False
        self._batch_active = False
        self._direct_batch_start = batch
        self._runner = Runner(Config(), emit=lambda event: self._events.put(('event', event)))
        self.state_label.configure(text='브라우저 여는 중')
        self.count_label.configure(text=self._counts(RunSummary(total=len(campaigns))))
        self.current_label.configure(text='현재 모금함: 없음')
        self.detail_label.configure(text='전용 브라우저에서 로그인 상태를 확인합니다. 등록 후 일괄 응원을 누르면 하트 응원을 순차 처리합니다.')

        def work():
            try:
                self._runner.run([c.url for c in campaigns], interact=self._interact, discover=login, batch=batch)
            except BaseException:
                self._events.put(('fatal', None))
            finally:
                self._events.put(('done', None))
        self._worker = Thread(target=work, name='together-browser', daemon=False)
        self._worker.start()

    def _interact(self, event, browser):
        if event.kind == 'review' and self._direct_batch_start:
            self._direct_batch_start = False
            return ManualAction.STOP if self._closing or self._pending else ManualAction.BATCH
        self._prompt_id += 1
        prompt_id = self._prompt_id
        self._events.put(('prompt', (prompt_id, event)))
        while True:
            if self._closing or self._pending:
                return ManualAction.STOP
            browser.pump_events(100)
            try:
                reply_id, action = self._actions.get_nowait()
                if reply_id == prompt_id:
                    return action
            except Empty:
                pass

    def _reply(self, action):
        if self._active_prompt is None:
            return
        self._actions.put((self._active_prompt, action))
        self._active_prompt = None
        self._prompt_kind = None
        self.start_button.configure(state='disabled')
        self.next_button.configure(state='disabled')
        self.restricted_button.configure(state='disabled')
        self.state_label.configure(text='진행 중')

    def _stop(self):
        self._pending = True
        if self._runner:
            self._runner.request_stop()
        self._active_prompt = None
        self.start_button.configure(state='disabled')
        self.next_button.configure(state='disabled')
        self.restricted_button.configure(state='disabled')
        self.stop_button.configure(state='disabled')
        self.state_label.configure(text='브라우저 정리 중')
        self.detail_label.configure(text='새 모금함은 열지 않습니다. 진행 중인 페이지 이동이 끝나면 닫습니다.')

    def _report_restriction(self):
        if self._active_prompt is not None:
            self._reply(ManualAction.RESTRICTED)
        elif self._runner and self._worker and self._worker.is_alive():
            self._runner.request_restriction()
            self._pending = True
            self.state_label.configure(text='제한으로 중단 중')
        self.auth_label.configure(text='로그인·접근 문제를 확인한 후 다시 실행하세요.')

    def _reset(self):
        if self._worker and self._worker.is_alive():
            return
        if not messagebox.askyesno('전용 프로필 초기화', '저장된 로그인 세션을 포함해 이 도우미의 전용 프로필을 삭제할까요?\n다음 실행에 다시 로그인해야 합니다.', parent=self):
            return
        self._busy()
        self.stop_button.configure(state='disabled')
        self.state_label.configure(text='전용 프로필 초기화 중')
        def work():
            try:
                reset_profile(confirmed=True)
                self._events.put(('reset', True))
            except Exception:
                self._events.put(('reset', False))
            finally:
                self._events.put(('done', None))
        self._worker = Thread(target=work, name='together-reset', daemon=False)
        self._worker.start()

    def _poll(self):
        while True:
            try:
                kind, value = self._events.get_nowait()
            except Empty:
                break
            if kind == 'prompt' and not self._pending and not self._closing:
                self._active_prompt, event = value
                self._prompt_kind = event.kind
                self.next_button.configure(state='normal')
                self.restricted_button.configure(state='normal')
                self.state_label.configure(text='공식 화면에서 직접 참여하세요' if event.kind == 'campaign' else '공식 화면에서 직접 로그인하세요')
                if event.kind == 'campaign':
                    self.next_button.configure(text='확인 / 다음 모금함', fg_color=ACCENT,
                                               hover_color='#184630', text_color='white')
                    self.detail_label.configure(text='직접 응원한 뒤 확인 / 다음 모금함을 누르세요. 마지막 항목에서 누르면 닫힙니다. 이 버튼은 응원 성공을 검증하지 않습니다.')
                elif event.kind == 'review':
                    self.state_label.configure(text='모금함 자동 등록 완료')
                    self.start_button.configure(text=f'일괄 응원 ({len(event.campaigns)}개)', state='normal')
                    self.next_button.configure(text='직접 참여로 열기', fg_color='#E4E9E6',
                                               hover_color='#CFD9D2', text_color=INK)
                    self.detail_label.configure(text='위의 일괄 응원 버튼을 누르면 등록된 모금함을 자동 처리합니다. 이미 응원한 곳은 건너뛰고 결과가 불명확하면 중단합니다.')
                else:
                    self.detail_label.configure(text='로그인과 모금함 주소 복사를 마쳤으면 확인 / 다음 모금함을 눌러 브라우저를 닫으세요. 복사한 주소를 입력란에 붙여 넣어 시작합니다.')
            elif kind == 'event':
                event = value
                if event.campaign:
                    self.current_label.configure(text=f'현재 모금함: {event.campaign.id} · {event.campaign.title[:65]}')
                if event.summary:
                    self.count_label.configure(text=self._counts(event.summary))
                if event.kind == 'auth':
                    labels = {'checking': '로그인 상태 확인 중', 'logged_out': '로그인 대기 중 · 브라우저에서 직접 로그인하세요.',
                              'logged_in': '로그인 확인 완료 · 공식 마이페이지에서 확인했습니다.',
                              'unknown': '로그인 확인 중 · 공식 화면을 유지해주세요.'}
                    self.auth_label.configure(text=labels.get(event.message, '로그인 확인 중'))
                    self.state_label.configure(text='로그인 완료 대기' if event.message != 'logged_in' else '로그인 확인 완료')
                    self.detail_label.configure(text='브라우저에서 로그인하면 별도 확인 버튼 없이 모금함 목록을 불러옵니다. 로그인 확인은 최대 5분간 기다립니다.')
                elif event.kind == 'collecting':
                    self.state_label.configure(text='공식 모금함 목록 불러오는 중')
                    self.detail_label.configure(text='일반 목록 화면을 순서대로 읽습니다. 최대 50개·10회 범위에서 등록하며 전체 사이트를 보장하지 않습니다.')
                elif event.kind == 'discovery_progress':
                    self.list_label.configure(text=f'모금함 목록 · 수집 {event.message}개')
                elif event.kind == 'discovered':
                    self.links.configure(state='normal')
                    self.links.delete('1.0', 'end')
                    self.links.insert('1.0', '\n'.join(c.url for c in event.campaigns))
                    self.links.configure(state='disabled')
                    self.list_label.configure(text=f'모금함 목록 · 등록 {len(event.campaigns)}개')
                elif event.kind == 'batch':
                    self._batch_active = True
                    self.start_button.configure(state='disabled')
                    self.next_button.configure(state='disabled')
                    self.restricted_button.configure(state='normal')
                    self.state_label.configure(text='일괄 응원 진행 중')
                    self.detail_label.configure(text='모금함마다 상태를 확인해 한 번씩 응원합니다. 완료·건너뜀·확인 불가 결과가 아래에 표시됩니다.')
                elif event.kind == 'current' and self._batch_active:
                    self.state_label.configure(text='일괄 응원 진행 중')
                elif event.kind == 'result' and self._batch_active:
                    self.detail_label.configure(text=event.message)
                if event.kind == 'error':
                    self._had_error = True
                    self.state_label.configure(text='작업 중단')
                    self.detail_label.configure(text='설치·프로필 충돌·접근 제한 또는 로그인 문제를 확인하세요. 자동 재시도하지 않습니다.')
                elif event.kind == 'summary' and not self._had_error:
                    if self._batch_active:
                        self.state_label.configure(text='일괄 응원 중단' if event.summary.stopped else '일괄 응원 완료')
                        self.detail_label.configure(text=f'완료 확인 {event.summary.confirmed}개 · 건너뜀 {event.summary.skipped}개 · 확인 불가 {event.summary.unknown}개. 결과가 불명확한 항목은 자동 재시도하지 않습니다.')
                    else:
                        self.state_label.configure(text='중지됨' if event.summary.stopped else '이번 실행 종료')
                        self.detail_label.configure(text='브라우저를 닫았습니다. 직접 참여 결과는 확인 불가로 표시하며 기부 성공을 추정하지 않습니다.')
            elif kind == 'reset':
                self.state_label.configure(text='프로필 초기화 완료' if value else '프로필 초기화 실패')
                self.detail_label.configure(text='다음 실행에 직접 로그인하세요.' if value else '다른 도우미와 전용 브라우저를 닫고 다시 확인하세요.')
            elif kind == 'fatal':
                self.state_label.configure(text='실행 오류')
                self.detail_label.configure(text='브라우저 설치와 전용 프로필 사용 여부를 확인하세요.')
            elif kind == 'done':
                self._pending = False
                self._idle()
        alive = self._worker is not None and self._worker.is_alive()
        if self._closing and not alive:
            self.destroy()
            return
        self.after(80, self._poll)

    def _close(self):
        self._closing = True
        self._stop()
        for widget in (self.start_button, self.login_button, self.file_button, self.reset_button):
            widget.configure(state='disabled')


def launch():
    ctk.set_appearance_mode('light')
    app = TogetherApp()
    app.mainloop()
