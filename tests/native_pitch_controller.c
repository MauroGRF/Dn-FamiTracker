/* Owned, read-only startup controller. Build only in worker; parent runs later.
 * Protocol: --startup-only LOWERCASE-SLUG; stdin status|close, stdout JSON lines.
 * Read-only --check-paths LOWERCASE-SLUG shares the guard and returns before launch.
 * No caller-supplied paths, process IDs, HWNDs, messages, or editing commands.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define CAP 32768
static PROCESS_INFORMATION child;
static HWND main_window;
static int modal_failure, dismissed;
static ULONGLONG deadline;
static DWORD input_idle_result, input_idle_error;
static const char *main_class_kind = "none", *readiness_failure = "none";

/* Resolve BCrypt exclusively in the system directory, without extra link flags. */
static int hash_matches(const wchar_t *path, const char *expected)
{
    HMODULE dll = NULL;
    HANDLE file = INVALID_HANDLE_VALUE;
    BCRYPT_ALG_HANDLE alg = NULL;
    BCRYPT_HASH_HANDLE hash = NULL;
    unsigned char bytes[8192], sum[32];
    char hex[65];
    DWORD count;
    int ok = 0;
    wchar_t system[MAX_PATH];
    NTSTATUS (WINAPI *open_alg)(BCRYPT_ALG_HANDLE *, LPCWSTR, LPCWSTR, ULONG) = NULL;
    NTSTATUS (WINAPI *create_hash)(BCRYPT_ALG_HANDLE, BCRYPT_HASH_HANDLE *, PUCHAR, ULONG, PUCHAR, ULONG, ULONG) = NULL;
    NTSTATUS (WINAPI *hash_data)(BCRYPT_HASH_HANDLE, PUCHAR, ULONG, ULONG) = NULL;
    NTSTATUS (WINAPI *finish)(BCRYPT_HASH_HANDLE, PUCHAR, ULONG, ULONG) = NULL;
    NTSTATUS (WINAPI *destroy)(BCRYPT_HASH_HANDLE) = NULL;
    NTSTATUS (WINAPI *close_alg)(BCRYPT_ALG_HANDLE, ULONG) = NULL;
#define LOAD_FN(var, name) do { FARPROC p = GetProcAddress(dll, name); if (!p) goto done; memcpy(&var, &p, sizeof(var)); } while (0)
    if (!GetSystemDirectoryW(system, MAX_PATH) || wcslen(system) + 12 >= MAX_PATH)
        goto done;
    wcscat(system, L"\\bcrypt.dll");
    dll = LoadLibraryW(system);
    if (!dll) goto done;
    LOAD_FN(open_alg, "BCryptOpenAlgorithmProvider");
    LOAD_FN(create_hash, "BCryptCreateHash");
    LOAD_FN(hash_data, "BCryptHashData");
    LOAD_FN(finish, "BCryptFinishHash");
    LOAD_FN(destroy, "BCryptDestroyHash");
    LOAD_FN(close_alg, "BCryptCloseAlgorithmProvider");
    if (open_alg(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) < 0 ||
        create_hash(alg, &hash, NULL, 0, NULL, 0, 0) < 0) goto done;
    /* Deny write/delete sharing while checking the candidate/fixture. */
    file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) goto done;
    for (;;) {
        if (!ReadFile(file, bytes, sizeof(bytes), &count, NULL)) goto done;
        if (!count) break;
        if (hash_data(hash, bytes, count, 0) < 0) goto done;
    }
    if (finish(hash, sum, sizeof(sum), 0) < 0) goto done;
    for (count = 0; count < 32; ++count) sprintf(hex + 2 * count, "%02x", sum[count]);
    ok = strcmp(hex, expected) == 0;
done:
    if (file != INVALID_HANDLE_VALUE) CloseHandle(file);
    if (hash && destroy) destroy(hash);
    if (alg && close_alg) close_alg(alg, 0);
    if (dll) FreeLibrary(dll);
    return ok;
}

static int safe_path(wchar_t *path, const wchar_t *repo)
{
    size_t start, i, segment, length;
    DWORD attr;
    /* repo comes only from the pinned helper's validated module-location suffix.
     * Python trusts canonical REPO; do not inspect Wine aliases above that root. */
    if (!repo || !repo[0]) return 0;
    start = wcslen(repo);
    if (wcslen(path) <= start || wcsncmp(path, repo, start) != 0 || path[start] != L'\\') return 0;
    ++start;
    /* Reject normalization/traversal aliases before any filesystem observation. */
    for (i = segment = start; ; ++i) {
        if (path[i] == L'/' || path[i] == L':') return 0;
        if (path[i] && path[i] != L'\\') continue;
        length = i - segment;
        /* Also excludes dot/dot-dot, empty components and trailing separators. */
        if (!length || path[i - 1] == L'.' || path[i - 1] == L' ') return 0;
        if (!path[i]) break;
        segment = i + 1;
    }
    /* Validate every component strictly BELOW repo, including the file leaf. */
    for (i = start; ; ++i) if (path[i] == L'\\' || !path[i]) {
        wchar_t separator = path[i];
        path[i] = 0;
        attr = GetFileAttributesW(path);
        path[i] = separator;
        if (attr == INVALID_FILE_ATTRIBUTES || (attr & FILE_ATTRIBUTE_REPARSE_POINT)) return 0;
        if (!separator) return 1;
    }
}

struct dialog_scan { int known, buttons, controls, unknown_text; HWND ok; };
static BOOL CALLBACK dialog_child(HWND window, LPARAM data)
{
    struct dialog_scan *scan = (struct dialog_scan *)data;
    wchar_t cls[64], text[256] = {0};
    DWORD pid = 0;
    DWORD_PTR result;
    if (++scan->controls > 32 || GetTickCount64() >= deadline) {
        modal_failure = 1; return FALSE;
    }
    GetWindowThreadProcessId(window, &pid);
    if (pid != child.dwProcessId) return TRUE;
    GetClassNameW(window, cls, 64);
    SendMessageTimeoutW(window, WM_GETTEXT, 256, (LPARAM)text,
        SMTO_ABORTIFHUNG | SMTO_BLOCK, 300, &result);
    if (wcscmp(cls, L"Button") == 0) {
        ++scan->buttons;
        if (GetDlgCtrlID(window) == IDOK) scan->ok = window;
    }
    if (wcscmp(cls, L"Static") == 0 &&
        (wcscmp(text, L"WASAPI error: Could not find sound device!") == 0 ||
         wcscmp(text, L"WASAPI error: Could not open audio stream!") == 0)) ++scan->known;
    else if (wcscmp(cls, L"Static") == 0 && text[0]) scan->unknown_text = 1;
    return TRUE;
}

static int is_main_class(const wchar_t *cls)
{
    return wcscmp(cls, L"AfxFrameOrView140s") == 0 ? 1 : wcsncmp(cls, L"Afx:", 4) == 0 ? 2 : 0;
}

static BOOL CALLBACK owned_window(HWND window, LPARAM unused)
{
    DWORD pid = 0;
    wchar_t cls[128];
    (void)unused;
    GetWindowThreadProcessId(window, &pid);
    if (pid != child.dwProcessId || !IsWindowVisible(window)) return TRUE;
    GetClassNameW(window, cls, 128);
    if (wcscmp(cls, L"#32770") == 0) {
        struct dialog_scan scan = {0, 0, 0, 0, NULL};
        DWORD_PTR result;
        EnumChildWindows(window, dialog_child, (LPARAM)&scan);
        if (!modal_failure && scan.known == 1 && !scan.unknown_text &&
            scan.buttons == 1 && scan.ok && dismissed < 2 &&
            SendMessageTimeoutW(scan.ok, BM_CLICK, 0, 0, SMTO_ABORTIFHUNG | SMTO_BLOCK, 500, &result)) {
            ++dismissed;
            puts("{\"event\":\"known_audio_dialog_dismissed\"}");
        } else {
            modal_failure = 1;
            puts("{\"event\":\"unknown_owned_modal\",\"ok\":false}");
        }
    } else if (is_main_class(cls) && GetWindow(window, GW_OWNER) == NULL) {
        main_window = window;
        main_class_kind = is_main_class(cls) == 1 ? "mfc_frame_140s" : "afx_dynamic";
    }
    return TRUE;
}

static void readiness_fields(void)
{
    printf(",\"main_class_kind\":\"%s\",\"input_idle_result\":%lu", main_class_kind, (unsigned long)input_idle_result);
    if (input_idle_result == WAIT_FAILED) printf(",\"input_idle_error\":%lu", (unsigned long)input_idle_error);
}

static int close_child(void)
{
    DWORD pre_wait = WaitForSingleObject(child.hProcess, 0), pre_code = 0, post_code = 0;
    BOOL pre_ok = GetExitCodeProcess(child.hProcess, &pre_code), post_ok;
    DWORD pre_error = pre_ok ? 0 : GetLastError(), post_error, pid = 0;
    DWORD_PTR result;
    const char *method = "already_exited";
    int forced = 0;
    if (!pre_ok || pre_code == STILL_ACTIVE) {
        if (main_window) GetWindowThreadProcessId(main_window, &pid);
        if (main_window && pid == child.dwProcessId) {
            method = "wm_close";
            SendMessageTimeoutW(main_window, WM_CLOSE, 0, 0,
                SMTO_ABORTIFHUNG | SMTO_BLOCK, 500, &result);
        }
        if (WaitForSingleObject(child.hProcess, 5000) != WAIT_OBJECT_0) {
            forced = 1;
            method = "terminate";
            TerminateProcess(child.hProcess, 91); /* ONLY the retained owned HANDLE. */
            WaitForSingleObject(child.hProcess, 2000);
        }
    }
    post_ok = GetExitCodeProcess(child.hProcess, &post_code);
    post_error = post_ok ? 0 : GetLastError();
    printf("{\"event\":\"closed\",\"forced\":%s,\"readiness_failure\":\"%s\",\"closure_method\":\"%s\","
           "\"pre_wait_result\":%lu,\"pre_signaled\":%s,\"pre_active\":%s,\"pre_exit_valid\":%s,\"post_exit_valid\":%s",
           forced ? "true" : "false", readiness_failure, method, (unsigned long)pre_wait,
           pre_wait == WAIT_OBJECT_0 ? "true" : "false", pre_wait == WAIT_TIMEOUT ? "true" : "false",
           pre_ok ? "true" : "false", post_ok ? "true" : "false");
    printf(",\"pre_exit_%s\":%lu,\"post_exit_%s\":%lu", pre_ok ? "code" : "error",
           (unsigned long)(pre_ok ? pre_code : pre_error), post_ok ? "code" : "error",
           (unsigned long)(post_ok ? post_code : post_error));
    readiness_fields(); puts("}");
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return forced;
}

int wmain(int argc, wchar_t **argv)
{
    const wchar_t suffix[] = L"\\artifacts\\controlled-pitch-acceptance\\build\\native_pitch_controller.exe";
    wchar_t *repo, *exe, *root, *fixture, *command;
    STARTUPINFOW startup = {0};
    size_t i, n, suffix_len = wcslen(suffix);
    int failure = 0, check_paths, accepted;
    int candidate_path, fixture_path, candidate_hash = 0, fixture_hash = 0;
    char input[32];
    size_t used = 0;
    HANDLE job = NULL, input_handle;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits;
    DWORD available, received, creation_error;
    LPWCH environment;
    BOOL created;
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc != 3 || (wcscmp(argv[1], L"--startup-only") != 0 && wcscmp(argv[1], L"--check-paths") != 0) ||
        !argv[2][0] || wcslen(argv[2]) > 120) return 2;
    check_paths = wcscmp(argv[1], L"--check-paths") == 0;
    for (i = 0; argv[2][i]; ++i)
        if (!((argv[2][i] >= L'a' && argv[2][i] <= L'z') ||
              (argv[2][i] >= L'0' && argv[2][i] <= L'9') || argv[2][i] == L'-')) return 2;
    if (GetEnvironmentVariableW(L"DNFT_BRIDGE_ALLOW_WRITE", NULL, 0)) return 2;
    repo = calloc(CAP, sizeof(wchar_t)); exe = calloc(CAP, sizeof(wchar_t));
    root = calloc(CAP, sizeof(wchar_t)); fixture = calloc(CAP, sizeof(wchar_t));
    command = calloc(2 * CAP, sizeof(wchar_t));
    if (!repo || !exe || !root || !fixture || !command) return 2;
    n = GetModuleFileNameW(NULL, repo, CAP);
    if (!n || n >= CAP || n <= suffix_len || wcscmp(repo + n - suffix_len, suffix) != 0) return 2;
    repo[n - suffix_len] = 0;
    if (wcslen(repo) > CAP - 512) return 2;
    swprintf(exe, CAP, L"%ls\\artifacts\\controlled-mcp-pitch\\e79ddb52\\app\\Dn-FamiTracker.exe", repo);
    swprintf(root, CAP, L"%ls\\artifacts\\controlled-pitch-acceptance\\%ls", repo, argv[2]);
    swprintf(fixture, CAP, L"%ls\\fixtureA.ftm", root);
    /* The read-only mode and startup consume exactly the same four guard results.
     * Never follow an internally rejected path merely to compute a digest. */
    candidate_path = safe_path(exe, repo);
    fixture_path = safe_path(fixture, repo);
    if (candidate_path)
        candidate_hash = hash_matches(exe, "a5f8c8fb6e0f7c5a1a4c101d06b52f5273ba6803746b1cbac3bc0dec8cc86ac2");
    if (fixture_path)
        fixture_hash = hash_matches(fixture, "3941bd2457d74964b885b8c3dddc0f2ccd6440bfaf282c4b211b20a09b08dd3b");
    accepted = candidate_path && fixture_path && candidate_hash && fixture_hash;
    if (check_paths) {
        printf("{\"candidate_path\":%s,\"candidate_hash_checked\":%s,\"candidate_hash\":%s,"
               "\"fixture_path\":%s,\"fixture_hash_checked\":%s,\"fixture_hash\":%s,\"accepted\":%s}\n",
               candidate_path ? "true" : "false", candidate_path ? "true" : "false", candidate_hash ? "true" : "false",
               fixture_path ? "true" : "false", fixture_path ? "true" : "false", fixture_hash ? "true" : "false",
               accepted ? "true" : "false");
        free(repo); free(exe); free(root); free(fixture); free(command);
        return accepted ? 0 : 2;
    }
    if (!accepted) {
        puts("{\"event\":\"candidate_or_fixture_refused\",\"ok\":false}"); return 2;
    }
    input_handle = GetStdHandle(STD_INPUT_HANDLE);
    job = CreateJobObjectW(NULL, NULL);
    memset(&limits, 0, sizeof(limits));
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
        printf("{\"event\":\"job_setup_failed\",\"win32_error\":%lu}\n", (unsigned long)GetLastError());
        if (job) CloseHandle(job);
        return 2;
    }
    swprintf(command, 2 * CAP, L"\"%ls\" \"%ls\"", exe, fixture);
    startup.cb = sizeof(startup);
    environment = GetEnvironmentStringsW();
    if (!environment) { CloseHandle(job); return 2; }
    /* Explicit copy of the runner-controlled helper environment; no write flag. */
    created = CreateProcessW(exe, command, NULL, NULL, FALSE,
        CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT, environment, root, &startup, &child);
    creation_error = GetLastError();
    FreeEnvironmentStringsW(environment);
    if (!created) {
        printf("{\"event\":\"create_process_failed\",\"win32_error\":%lu}\n", (unsigned long)creation_error);
        CloseHandle(job); return 2;
    }
    if (!AssignProcessToJobObject(job, child.hProcess) || ResumeThread(child.hThread) == (DWORD)-1) {
        printf("{\"event\":\"child_job_failed\",\"win32_error\":%lu}\n", (unsigned long)GetLastError());
        TerminateProcess(child.hProcess, 92); WaitForSingleObject(child.hProcess, 2000);
        CloseHandle(child.hThread); CloseHandle(child.hProcess); CloseHandle(job); return 2;
    }
    /* The number is diagnostic only: it is NEVER a Linux signal target. */
    printf("{\"event\":\"started\",\"windows_pid\":%lu}\n", (unsigned long)child.dwProcessId);
    deadline = GetTickCount64() + 60000;
    input_idle_result = WaitForInputIdle(child.hProcess, 10000);
    if (input_idle_result == WAIT_FAILED) input_idle_error = GetLastError();
    for (i = 0; i < 200 && !main_window && !modal_failure; ++i) {
        if (WaitForSingleObject(child.hProcess, 0) == WAIT_OBJECT_0) break;
        EnumWindows(owned_window, 0);
        if (!main_window) Sleep(50);
    }
    if (!main_window || modal_failure) failure = 1;
    if (!failure) { Sleep(500); EnumWindows(owned_window, 0); }
    if (modal_failure) failure = 1;
    if (failure) readiness_failure = modal_failure ? "modal_failure" :
        WaitForSingleObject(child.hProcess, 0) == WAIT_OBJECT_0 ? "child_exited" : "main_window_missing";
    if (!failure) { printf("{\"event\":\"ready\",\"ok\":true"); readiness_fields(); puts("}"); }
    while (!failure && GetTickCount64() < deadline) {
        EnumWindows(owned_window, 0);
        if (modal_failure || WaitForSingleObject(child.hProcess, 0) == WAIT_OBJECT_0) { failure = 1; break; }
        if (!PeekNamedPipe(input_handle, NULL, 0, NULL, &available, NULL)) break; /* EOF: normal close. */
        if (!available) { Sleep(50); continue; }
        if (!ReadFile(input_handle, input + used, 1, &received, NULL) || !received) break;
        if (input[used] == '\n') {
            input[used] = 0;
            if (strcmp(input, "close") == 0) break;
            if (strcmp(input, "status") != 0) { failure = 1; break; }
            puts("{\"event\":\"status\",\"ok\":true}");
            used = 0;
        } else if (++used == sizeof(input) - 1) { failure = 1; break; }
    }
    if (GetTickCount64() >= deadline) failure = 1;
    failure |= close_child();
    CloseHandle(job);
    free(repo); free(exe); free(root); free(fixture); free(command);
    return failure ? 1 : 0;
}
