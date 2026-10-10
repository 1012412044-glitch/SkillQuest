function Topbar() {
  return (
    <header className="topbar">
      <div>
        <strong>SkillQuest workspace</strong>
      </div>

      <div className="topbar-right">
        <button>⌕</button>
        <button>♧</button>

        <div className="user-avatar">U</div>
      </div>
    </header>
  );
}

export default Topbar;