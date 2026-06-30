import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { Plus, ExternalLink, Trash2, X, Sparkles, Activity, Globe } from "lucide-react";
import DashboardChatSidebar from "../components/DashboardChatSidebar";
import { ThemeContext } from "../context/ThemeContext";
import Fuse from "fuse.js";
import api from "../services/api";

const Dashboard = () => {
  const { theme } = React.useContext(ThemeContext);
  const navigate = useNavigate();

  // State for data from backend
  const [allCompanies, setAllCompanies] = React.useState([]);
  const [news, setNews] = React.useState([]);
  const [analytics, setAnalytics] = React.useState(null);
  const [lastUpdate, setLastUpdate] = React.useState(null);

  // Advanced Insights State
  const [marketAlerts, setMarketAlerts] = React.useState([]);
  const [sentimentIndex, setSentimentIndex] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState(null);

  // Pathway Intelligence State
  const [highImpactEvents, setHighImpactEvents] = React.useState([]);
  const [companyRisk, setCompanyRisk]         = React.useState([]);
  const [macroTrends, setMacroTrends]         = React.useState([]);

  const [loadingSteps, setLoadingSteps] = React.useState([]);
  const [currentLoadingStep, setCurrentLoadingStep] = React.useState(null);

  // Initialize watchlist from localStorage (moved here before useEffect)
  const [watchlist, setWatchlist] = React.useState(() => {
    const saved = localStorage.getItem("watchlist");
    return saved ? JSON.parse(saved) : [];
  });

  // Persist watchlist to localStorage whenever it changes
  React.useEffect(() => {
    localStorage.setItem("watchlist", JSON.stringify(watchlist));
  }, [watchlist]);

  // Fetch data from backend on mount
  React.useEffect(() => {
    const fetchData = async () => {
      try {
        setLoading(true);
        setLoadingSteps([]);
        
        // Step 1: Fetching companies
        setCurrentLoadingStep('Loading company data...');
        setLoadingSteps([{ step: 1, message: 'Fetching companies...', timestamp: Date.now() }]);
        const companiesPromise = api.getCompanies();
        
        // Step 2: Fetching news
        setCurrentLoadingStep('Loading latest news...');
        setLoadingSteps(prev => [...prev, { step: 2, message: 'Fetching news articles...', timestamp: Date.now() }]);
        const newsPromise = api.getEnrichedNews(350);
        
        // Step 3: Fetching analytics
        setCurrentLoadingStep('Loading analytics...');
        setLoadingSteps(prev => [...prev, { step: 3, message: 'Analyzing market data...', timestamp: Date.now() }]);
        const analyticsPromise = api.getAnalytics();
        
        const [companiesData, newsData, analyticsData] = await Promise.all([
          companiesPromise,
          newsPromise,
          analyticsPromise,
        ]);
        setAllCompanies(companiesData || []);

        // Fetch intelligence data (Pathway outputs) — non-blocking
        api.getHighImpactEvents(20).then(d => setHighImpactEvents(d?.events || [])).catch(() => {});
        api.getCompanyRisk(20).then(d => setCompanyRisk(d?.companies || [])).catch(() => {});
        api.getMacroTrends(15).then(d => setMacroTrends(d?.themes || [])).catch(() => {});

        console.log("✅ Companies loaded:", companiesData?.length, "companies");
        console.log("📊 Sample company data:", companiesData?.[0]);
        // Ensure newsData is always an array - API returns {count, data} or {count, articles}
        const newsArray = Array.isArray(newsData)
          ? newsData
          : newsData?.data || newsData?.articles || [];
        // Sort news by date (latest first)
        const sortedNews = newsArray.sort((a, b) => {
          const dateA = new Date(a.date || a.published || 0);
          const dateB = new Date(b.date || b.published || 0);
          return dateB - dateA; // Descending order (latest first)
        });
        setNews(sortedNews);
        console.log("✅ News loaded:", sortedNews.length, "articles");
        console.log("📊 Analytics loaded:", analyticsData);
        console.log("📊 Projects metrics:", analyticsData?.projects);
        setAnalytics(analyticsData);
        setError(null);
        
        // Final step
        setLoadingSteps(prev => [...prev, { step: 4, message: 'Dashboard ready!', timestamp: Date.now() }]);
        setCurrentLoadingStep(null);
      } catch (err) {
        console.error("Error fetching data:", err);
        setError("Failed to load data. Please check if backend is running.");
        // Fallback to empty arrays
        setAllCompanies([]);
        setNews([]);
        setCurrentLoadingStep(null);
      } finally {
        setLoading(false);
      }
    };

    fetchData();

    // Set up WebSocket for real-time updates
    try {
      api.initWebSocket();

      // Listen for analytics updates (broadcast every 10 seconds)
      api.onDataUpdate("analytics", (data) => {
        console.log("📊 Analytics updated via WebSocket:", data);
        setAnalytics(data);
        setLastUpdate(new Date().toLocaleTimeString());
      });

      // Incremental state patching for PostgreSQL triggers
      api.onDataUpdate("company_updated", (company) => {
        setAllCompanies(prev => {
          const idx = prev.findIndex(c => c.ticker === company.ticker);
          if (idx >= 0) {
            const newArr = [...prev];
            newArr[idx] = { ...newArr[idx], ...company };
            return newArr;
          }
          return [...prev, company];
        });

        // Also update watchlist if it's there
        setWatchlist(prev => {
          const idx = prev.findIndex(c => c.ticker === company.ticker || c.id === company.ticker);
          if (idx >= 0) {
            const newArr = [...prev];
            newArr[idx] = { ...newArr[idx], ...company };
            return newArr;
          }
          return prev;
        });
      });

      api.onDataUpdate("news_added", (article) => {
        setNews(prev => {
          const exists = prev.some(n => n.news_id === article.news_id);
          if (exists) return prev;
          const newArr = [article, ...prev];
          return newArr.sort((a, b) => new Date(b.published || 0) - new Date(a.published || 0)).slice(0, 50);
        });
      });

      api.onDataUpdate("news_removed", (data) => {
        setNews(prev => prev.filter(n => n.news_id !== data.id));
      });

      // Listen for watchlist commands (from other tabs or AI bot)
      let addWatchlistTimeout = null;
      api.onDataUpdate("add_to_watchlist", (data) => {
        console.log("➕ ADD TO WATCHLIST EVENT RECEIVED:", data);

        // Debounce to prevent duplicate events
        if (addWatchlistTimeout) {
          console.log("⏱️ Ignoring duplicate add to watchlist event");
          return;
        }

        const { company_name, company_symbol } = data;

        // First try to find in allCompanies list
        setAllCompanies((currentCompanies) => {
          const company = currentCompanies.find(
            (c) =>
              c.name?.toLowerCase() === company_name?.toLowerCase() ||
              c.company_name?.toLowerCase() === company_name?.toLowerCase() ||
              c.id?.toLowerCase() === company_symbol?.toLowerCase() ||
              c.ticker?.toLowerCase() === company_symbol?.toLowerCase()
          );

          if (company) {
            // Check if already in watchlist and add if not
            setWatchlist((prev) => {
              const alreadyInWatchlist = prev.some((c) => c.id === company.id);
              if (!alreadyInWatchlist) {
                console.log(
                  "✅ Syncing watchlist: added",
                  company.name || company.company_name
                );
                return [...prev, company];
              } else {
                console.log("ℹ️ Company already in watchlist (no sync needed)");
                return prev;
              }
            });
          } else {
            console.log(
              "⚠️ Company not found in allCompanies, trying to fetch..."
            );
            // If company not found in local list, fetch it from backend
            api
              .getCompanyById(company_symbol)
              .then((result) => {
                if (result.success && result.data) {
                  const fetchedCompany = result.data;
                  setWatchlist((prev) => {
                    const alreadyInWatchlist = prev.some(
                      (c) => c.id === fetchedCompany.ticker
                    );
                    if (!alreadyInWatchlist) {
                      console.log(
                        "✅ Syncing watchlist: added (fetched)",
                        fetchedCompany.company_name
                      );
                      return [
                        ...prev,
                        {
                          id: fetchedCompany.ticker,
                          name: fetchedCompany.company_name,
                          company_name: fetchedCompany.company_name,
                          ticker: fetchedCompany.ticker,
                          industry: fetchedCompany.industry,
                          esg_score: fetchedCompany.esg_score,
                        },
                      ];
                    }
                    return prev;
                  });
                }
              })
              .catch((err) => {
                console.error("❌ Error fetching company:", err);
              });
          }

          return currentCompanies; // Return unchanged
        });

        // Set timeout to allow next add after 500ms
        addWatchlistTimeout = setTimeout(() => {
          addWatchlistTimeout = null;
        }, 500);
      });

      let removeWatchlistTimeout = null;
      api.onDataUpdate("remove_from_watchlist", (data) => {
        console.log("➖ REMOVE FROM WATCHLIST EVENT RECEIVED:", data);

        // Debounce to prevent duplicate events
        if (removeWatchlistTimeout) {
          console.log("⏱️ Ignoring duplicate remove from watchlist event");
          return;
        }

        const { company_name } = data;

        // Find and remove the company (sync from other tabs/AI)
        setWatchlist((prev) => {
          const filtered = prev.filter(
            (c) =>
              c.name?.toLowerCase() !== company_name?.toLowerCase() &&
              c.company_name?.toLowerCase() !== company_name?.toLowerCase() &&
              c.id?.toLowerCase() !== company_name?.toLowerCase()
          );
          if (filtered.length < prev.length) {
            console.log("✅ Syncing watchlist: removed", company_name);
          } else {
            console.log("ℹ️ Company not in watchlist (no sync needed)");
          }
          return filtered;
        });

        // Set timeout to allow next remove after 500ms
        removeWatchlistTimeout = setTimeout(() => {
          removeWatchlistTimeout = null;
        }, 500);
      });

      // Listen for watchlist requests from backend (AI chatbot)
      api.onDataUpdate("request_watchlist", () => {
        console.log("📋 Backend requested watchlist");
        // Send current watchlist to backend
        const socket = api.initWebSocket();
        socket.emit("watchlist_update", { watchlist });
      });

      api.onDataUpdate("trend_updated", (trend) => {
        setMacroTrends(prev => {
          let newArr = [...prev];
          const idx = newArr.findIndex(t => t.theme === trend.theme);
          if (idx >= 0) {
            newArr[idx] = { ...newArr[idx], ...trend };
          } else {
            newArr.push(trend);
          }
          // Re-sort to ensure top theme stays at the top
          return newArr.sort((a, b) => (b.article_count || 0) - (a.article_count || 0));
        });
      });

      api.onDataUpdate("event_updated", (event) => {
        setHighImpactEvents(prev => {
          const idx = prev.findIndex(e => e.event_id === event.event_id);
          if (idx >= 0) {
            const newArr = [...prev];
            newArr[idx] = { ...newArr[idx], ...event };
            return newArr;
          }
          return [...prev, event];
        });
      });

      api.onDataUpdate("event_removed", (data) => {
        setHighImpactEvents(prev => prev.filter(e => e.event_id !== data.id));
      });

      api.onDataUpdate("project_updated", (project) => {
        setProjects(prev => {
          const idx = prev.findIndex(p => p.project_id === project.project_id);
          if (idx >= 0) {
            const newArr = [...prev];
            newArr[idx] = { ...newArr[idx], ...project };
            return newArr;
          }
          return [...prev, project];
        });
      });

    } catch (err) {
      console.warn("WebSocket not available:", err);
    }
  }, []);

  // Send watchlist updates to backend whenever it changes
  React.useEffect(() => {
    try {
      const socket = api.initWebSocket();
      if (socket && socket.connected) {
        socket.emit("watchlist_update", { watchlist });
        console.log("📋 Sent watchlist update to backend:", watchlist.length, "companies");
      }
    } catch (err) {
      console.warn("Could not send watchlist update:", err);
    }
  }, [watchlist]);

  // Set default companies when data loads and watchlist is empty
  React.useEffect(() => {
    if (allCompanies.length > 0 && watchlist.length === 0) {
      // Helper to convert ESG rating to numeric for sorting
      const esgToNumeric = (rating) => {
        const ratingMap = {
          AAA: 100,
          AA: 90,
          A: 80,
          BBB: 70,
          BB: 60,
          B: 50,
          CCC: 40,
        };
        return ratingMap[rating] || 0;
      };

      // Get top 3 companies by ESG rating
      const topCompanies = [...allCompanies]
        .sort((a, b) => esgToNumeric(b.esg_rating) - esgToNumeric(a.esg_rating))
        .slice(0, 3);

      if (topCompanies.length > 0) {
        setWatchlist(topCompanies);
        console.log(
          "📊 Default watchlist set with top ESG companies:",
          topCompanies.map((c) => c.name || c.company_name)
        );
      }
    }
  }, [allCompanies]);

  const [searchQuery, setSearchQuery] = React.useState("");
  const [suggestions, setSuggestions] = React.useState([]);
  const [showSuggestions, setShowSuggestions] = React.useState(false);

  // Add Company Modal State
  const [isAddModalOpen, setIsAddModalOpen] = React.useState(false);
  const [addSearchQuery, setAddSearchQuery] = React.useState("");
  const [addSuggestions, setAddSuggestions] = React.useState([]);

  // Initialize Fuse for fuzzy search (for Add Company modal)
  const fuse = React.useMemo(() => {
    return new Fuse(allCompanies, {
      keys: ["name", "id", "industry"],
      threshold: 0.4,
      distance: 100,
    });
  }, [allCompanies]);

  // Add Modal Search Effect
  React.useEffect(() => {
    if (addSearchQuery.trim() === "") {
      setAddSuggestions([]);
      return;
    }
    const results = fuse.search(addSearchQuery);

    // Remove duplicates by using unique IDs
    const uniqueCompanies = [];
    const seenIds = new Set();

    for (const result of results) {
      const company = result.item;
      const id = company.ticker || company.id;
      if (!seenIds.has(id)) {
        seenIds.add(id);
        uniqueCompanies.push(company);
      }
    }

    setAddSuggestions(uniqueCompanies);
  }, [addSearchQuery, fuse]);

  const handleNavigateToCompany = (companyId) => {
    navigate(`/report/${companyId}`);
    setSearchQuery("");
    setSuggestions([]);
    setShowSuggestions(false);
  };

  const addToWatchlist = async (company) => {
    // Check if already in watchlist
    if (watchlist.some((c) => c.id === company.id)) {
      console.log("ℹ️ Company already in watchlist");
      setAddSearchQuery("");
      setAddSuggestions([]);
      setIsAddModalOpen(false);
      return;
    }

    try {
      const companyName = company.name || company.company_name || company.id;
      const companySymbol = company.ticker || company.id;

      console.log("📤 Sending add to watchlist:", {
        companyName,
        companySymbol,
        company,
      });

      // Optimistically add to watchlist immediately for better UX
      setWatchlist([...watchlist, company]);

      // Call backend to broadcast watchlist addition to all connected clients
      await api.addToWatchlist(companyName, companySymbol);
      console.log("✅ Add to watchlist request sent to backend");

      // Close modal and clear search
      setAddSearchQuery("");
      setAddSuggestions([]);
      setIsAddModalOpen(false);
    } catch (error) {
      console.error("❌ Failed to call backend add to watchlist:", error);
      // Already added optimistically, so no need to add again
      setAddSearchQuery("");
      setAddSuggestions([]);
      setIsAddModalOpen(false);
    }
  };

  const removeFromWatchlist = async (e, companyId) => {
    e.preventDefault();
    e.stopPropagation();

    try {
      // Find company name for the backend call
      const company = watchlist.find((c) => c.id === companyId);
      const companyName = company?.name || company?.company_name || companyId;

      console.log("📤 Sending remove from watchlist:", companyName);

      // Optimistically remove from watchlist immediately for better UX
      setWatchlist(watchlist.filter((c) => c.id !== companyId));

      // Call backend to broadcast watchlist removal to all connected clients
      await api.removeFromWatchlist(companyName);
      console.log("✅ Remove from watchlist request sent to backend");
    } catch (error) {
      console.error("❌ Failed to call backend remove from watchlist:", error);
      // Already removed optimistically, so it's fine
    }
  };

  const getSentimentColor = (sentiment) => {
    switch (sentiment) {
      case "Positive":
        return "bg-green-100 text-green-800";
      case "Negative":
        return "bg-red-100 text-red-800";
      default:
        return "bg-gray-100 text-gray-800";
    }
  };

  const formatDate = (dateString) => {
    const date = new Date(dateString);
    return date.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  };

  const stripHtml = (html) => {
    if (!html) return "";
    const tmp = document.createElement("DIV");
    tmp.innerHTML = html;
    return tmp.textContent || tmp.innerText || "";
  };

  return (
    <div
      className={`min-h-screen ${
        theme === "dark"
          ? "bg-gradient-to-br from-slate-950 via-slate-900 to-slate-950"
          : "bg-gradient-to-br from-gray-50 via-white to-gray-50"
      } relative`}
    >
      {/* Loading State */}
      {loading && (
        <div className="flex items-center justify-center min-h-screen p-4">
          <div className="max-w-md w-full">
            {/* Loading Header */}
            <div className="text-center mb-8">
              <div className="relative inline-flex items-center justify-center mb-6">
                <div className="animate-spin rounded-full h-16 w-16 border-b-2 border-green-500"></div>
                <Sparkles className="absolute w-6 h-6 text-green-400 animate-pulse" />
              </div>
              <h2 className={`text-2xl font-bold text-green-400 mb-2`}>
                Loading Dashboard
              </h2>
              <p className={theme === "dark" ? "text-slate-400" : "text-gray-600"}>
                Setting up your ESG intelligence platform...
              </p>
            </div>

            {/* Current Progress */}
            {currentLoadingStep && (
              <div className={`backdrop-blur-sm rounded-lg p-4 mb-4 border ${
                theme === "dark" 
                  ? "bg-slate-800/50 border-green-500/20" 
                  : "bg-white/80 border-green-500/30"
              }`}>
                <div className="flex items-center space-x-3">
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-green-400"></div>
                  <p className="text-green-400 font-medium">{currentLoadingStep}</p>
                </div>
              </div>
            )}

            {/* Progress Steps */}
            {loadingSteps.length > 0 && (
              <div className="space-y-3">
                <h3 className={`text-sm font-semibold mb-3 ${
                  theme === "dark" ? "text-slate-300" : "text-gray-700"
                }`}>
                  Progress:
                </h3>
                {loadingSteps.map((step, index) => (
                  <div 
                    key={index}
                    className={`flex items-start space-x-3 rounded-lg p-3 border animate-slideIn ${
                      theme === "dark" 
                        ? "bg-slate-800/30 border-slate-700/50" 
                        : "bg-white/50 border-gray-300/50"
                    }`}
                    style={{ animationDelay: `${index * 100}ms` }}
                  >
                    <div className="flex-shrink-0 mt-0.5">
                      <div className="w-5 h-5 rounded-full bg-green-500/20 border-2 border-green-500 flex items-center justify-center">
                        <div className="w-2 h-2 rounded-full bg-green-400"></div>
                      </div>
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className={`text-sm ${
                        theme === "dark" ? "text-slate-300" : "text-gray-700"
                      }`}>
                        {step.message}
                      </p>
                      <p className={`text-xs mt-1 ${
                        theme === "dark" ? "text-slate-500" : "text-gray-500"
                      }`}>
                        {new Date(step.timestamp).toLocaleTimeString()}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Loading Animation */}
            <div className="mt-6 flex justify-center space-x-1">
              <div className="w-2 h-2 bg-green-500 rounded-full animate-bounce"></div>
              <div className="w-2 h-2 bg-green-500 rounded-full animate-bounce" style={{ animationDelay: '0.1s' }}></div>
              <div className="w-2 h-2 bg-green-500 rounded-full animate-bounce" style={{ animationDelay: '0.2s' }}></div>
            </div>
          </div>
        </div>
      )}

      {/* Error State */}
      {error && !loading && (
        <div className="flex items-center justify-center min-h-screen p-4">
          <div
            className={`max-w-md p-6 rounded-lg ${
              theme === "dark"
                ? "bg-slate-800 text-white"
                : "bg-white text-gray-900"
            }`}
          >
            <h2 className="text-xl font-bold mb-2 text-red-500">
              Error Loading Data
            </h2>
            <p
              className={theme === "dark" ? "text-slate-300" : "text-gray-700"}
            >
              {error}
            </p>
            <p
              className={`mt-4 text-sm ${
                theme === "dark" ? "text-slate-400" : "text-gray-600"
              }`}
            >
              Make sure the backend server is running on port 5001.
            </p>
            <button
              onClick={() => window.location.reload()}
              className="mt-4 px-4 py-2 bg-green-500 text-white rounded-lg hover:bg-green-600"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Main Content - Only show when not loading and no error */}
      {!loading && !error && (
        <>
          {/* Animated background elements */}
          <div className="absolute inset-0 overflow-hidden pointer-events-none">
            <div className="absolute top-20 left-20 w-96 h-96 bg-green-500/10 rounded-full blur-3xl animate-float"></div>
            <div
              className="absolute bottom-20 right-20 w-96 h-96 bg-emerald-500/10 rounded-full blur-3xl animate-float"
              style={{ animationDelay: "1s" }}
            ></div>
            <div
              className="absolute top-1/2 left-1/2 w-96 h-96 bg-emerald-500/10 rounded-full blur-3xl animate-float"
              style={{ animationDelay: "2s" }}
            ></div>
          </div>
          {/* Add Company Modal */}
          {isAddModalOpen && (
            <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-fadeIn">
              <div
                className={`w-full max-w-md p-6 rounded-2xl shadow-2xl ${
                  theme === "dark"
                    ? "bg-slate-900 border border-slate-700"
                    : "bg-white"
                } transform transition-all scale-100`}
              >
                <div className="flex justify-between items-center mb-6">
                  <h2
                    className={`text-2xl font-bold ${
                      theme === "dark" ? "text-white" : "text-gray-900"
                    }`}
                  >
                    Add to Watchlist
                  </h2>
                  <button
                    onClick={() => setIsAddModalOpen(false)}
                    className={`p-2 rounded-full ${
                      theme === "dark"
                        ? "hover:bg-slate-800 text-slate-400"
                        : "hover:bg-gray-100 text-gray-500"
                    }`}
                  >
                    <X className="w-6 h-6" />
                  </button>
                </div>

                <div className="relative mb-6">
                  <input
                    type="text"
                    value={addSearchQuery}
                    onChange={(e) => setAddSearchQuery(e.target.value)}
                    placeholder="Search company name or ticker..."
                    autoFocus
                    className={`w-full px-4 py-3 rounded-xl border ${
                      theme === "dark"
                        ? "bg-slate-800 border-slate-600 text-white placeholder-slate-400 focus:border-green-500"
                        : "bg-gray-50 border-gray-300 text-gray-900 focus:border-green-500"
                    } focus:outline-none focus:ring-2 focus:ring-green-500/20 transition-all`}
                  />
                </div>

                <div
                  className={`max-h-60 overflow-y-auto rounded-xl ${
                    theme === "dark" ? "bg-slate-800/50" : "bg-gray-50"
                  } custom-scrollbar`}
                >
                  {addSearchQuery && addSuggestions.length > 0 ? (
                    addSuggestions.map((company) => (
                      <button
                        key={company.id}
                        onClick={() => addToWatchlist(company)}
                        className={`w-full px-4 py-3 flex items-center justify-between group transition-colors ${
                          theme === "dark"
                            ? "hover:bg-slate-700 text-slate-200"
                            : "hover:bg-gray-200 text-gray-700"
                        }`}
                      >
                        <div className="text-left">
                          <div className="font-semibold">{company.name}</div>
                          <div
                            className={`text-xs ${
                              theme === "dark"
                                ? "text-slate-400"
                                : "text-gray-500"
                            }`}
                          >
                            {company.id} • {company.industry}
                          </div>
                        </div>
                        {watchlist.some((c) => c.id === company.id) ? (
                          <span className="text-xs text-green-500 font-medium px-2 py-1 bg-green-500/10 rounded">
                            Added
                          </span>
                        ) : (
                          <Plus className="w-5 h-5 text-green-500 opacity-0 group-hover:opacity-100 transition-opacity" />
                        )}
                      </button>
                    ))
                  ) : addSearchQuery ? (
                    <div
                      className={`p-4 text-center ${
                        theme === "dark" ? "text-slate-400" : "text-gray-500"
                      }`}
                    >
                      No companies found
                    </div>
                  ) : (
                    <div
                      className={`p-4 text-center ${
                        theme === "dark" ? "text-slate-500" : "text-gray-400"
                      }`}
                    >
                      Type to search...
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 relative z-10">
            <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr_384px] gap-8 min-h-[calc(100vh-8rem)]">
              {/* Left Column - Chat Sidebar */}
              <DashboardChatSidebar />

              {/* Middle Column - Main Content */}
              <main className="col-span-1 flex flex-col max-h-[calc(100vh-8rem)]">
                
                {/* Advanced Stream Analytics: Market Alerts */}
                {marketAlerts && marketAlerts.length > 0 && (
                  <div className="mb-4 space-y-3">
                    {marketAlerts.map((alert, idx) => (
                      <div key={idx} className="bg-red-500/10 border border-red-500/30 rounded-lg p-4 flex items-start gap-4 animate-slideIn">
                        <div className="p-2 bg-red-500/20 rounded-full">
                          <Activity className="w-5 h-5 text-red-500 animate-pulse" />
                        </div>
                        <div>
                          <h3 className="text-red-500 font-bold text-sm uppercase tracking-wider">
                            Pathway Market Shock Detected
                          </h3>
                          <p className={`text-sm ${theme === "dark" ? "text-slate-300" : "text-gray-700"} mt-1`}>
                            {alert.message}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Header Section */}
                <div className="mb-4">
                  <div className="flex items-center justify-between animate-slideIn mb-4">
                    <div>
                      <h1 className="text-2xl font-bold bg-gradient-to-r from-green-500 via-emerald-400 to-green-600 bg-clip-text text-transparent drop-shadow-2xl gradient-animate">
                        Sustainability Watchlist
                      </h1>
                      <div className="flex items-center gap-4 mt-1">
                        <p
                          className={`${
                            theme === "dark"
                              ? "text-slate-400"
                              : "text-slate-600"
                          } text-sm animate-fadeIn`}
                          style={{ animationDelay: "0.2s" }}
                        >
                          Track Companies' ESG Performance & Innovation
                        </p>
                        {lastUpdate && (
                          <div className="flex items-center gap-2 text-xs">
                            <span className="flex h-2 w-2 relative">
                              <span className="animate-ping absolute inline-flex h-2 w-2 rounded-full bg-green-400 opacity-75"></span>
                              <span className="relative inline-flex rounded-full h-2 w-2 bg-green-500"></span>
                            </span>
                            <span
                              className={
                                theme === "dark"
                                  ? "text-green-400"
                                  : "text-green-600"
                              }
                            >
                              Live • Updated {lastUpdate}
                            </span>
                            {sentimentIndex && sentimentIndex.length > 0 && (
                              <div className="ml-4 flex gap-3 px-3 py-1 bg-green-500/10 rounded-full border border-green-500/20">
                                <span className="font-semibold text-[10px] uppercase text-green-500 tracking-wider">Market Sentiment:</span>
                                {sentimentIndex.map((s, idx) => (
                                  <span key={idx} className={s.sentiment === 'Positive' ? 'text-green-500' : s.sentiment === 'Negative' ? 'text-red-500' : 'text-gray-400'}>
                                    {s.sentiment === 'Positive' ? '📈' : s.sentiment === 'Negative' ? '📉' : '➖'} {s.count}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </div>

                    <button
                      onClick={() => setIsAddModalOpen(true)}
                      className="group relative flex items-center space-x-2 bg-gradient-to-r from-green-600 via-emerald-600 to-green-600 text-white px-4 py-2 rounded-lg shadow-lg shadow-green-500/40 hover:shadow-2xl hover:shadow-green-500/60 transition-all duration-300 hover:scale-105 overflow-hidden"
                    >
                      <div className="absolute inset-0 bg-gradient-to-r from-green-500 via-emerald-500 to-green-500 opacity-0 group-hover:opacity-100 transition-opacity duration-300"></div>
                      <Plus className="w-4 h-4 relative z-10 group-hover:rotate-90 transition-transform duration-300" />
                      <span className="font-semibold text-sm relative z-10">
                        Add Company
                      </span>
                    </button>
                  </div>

                  {/* Live Analytics Stats (original ESG metrics) */}
                  {analytics && (
                    <div
                      className="grid grid-cols-3 gap-4 mb-4 animate-slideIn"
                      style={{ animationDelay: "0.15s" }}
                    >
                      <div className={`p-4 rounded-xl border backdrop-blur-md transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-slate-900/60 border-emerald-500/20 shadow-lg shadow-emerald-900/10" : "bg-white/80 border-emerald-200 shadow-sm"
                      }`}>
                        <p className={`text-xs mb-1 uppercase tracking-widest font-semibold ${
                          theme === "dark" ? "text-emerald-500/70" : "text-emerald-600"
                        }`}>Total Projects</p>
                        <p className={`text-2xl font-bold ${
                          theme === "dark" ? "text-emerald-400" : "text-emerald-700"
                        }`}>{analytics.projects?.total?.toLocaleString() || 0}</p>
                      </div>
                      <div className={`p-4 rounded-xl border backdrop-blur-md transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-slate-900/60 border-teal-500/20 shadow-lg shadow-teal-900/10" : "bg-white/80 border-teal-200 shadow-sm"
                      }`}>
                        <p className={`text-xs mb-1 uppercase tracking-widest font-semibold ${
                          theme === "dark" ? "text-teal-500/70" : "text-teal-600"
                        }`}>Carbon Credits</p>
                        <p className={`text-2xl font-bold ${
                          theme === "dark" ? "text-teal-400" : "text-teal-700"
                        }`}>{((analytics.projects?.total_supply || 0) / 1000000).toFixed(1)}M</p>
                      </div>
                      <div className={`p-4 rounded-xl border backdrop-blur-md transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-slate-900/60 border-cyan-500/20 shadow-lg shadow-cyan-900/10" : "bg-white/80 border-cyan-200 shadow-sm"
                      }`}>
                        <p className={`text-xs mb-1 uppercase tracking-widest font-semibold ${
                          theme === "dark" ? "text-cyan-500/70" : "text-cyan-600"
                        }`}>Avg Price</p>
                        <p className={`text-2xl font-bold ${
                          theme === "dark" ? "text-cyan-400" : "text-cyan-700"
                        }`}>${(analytics.projects?.avg_price || 0).toFixed(2)}</p>
                      </div>
                    </div>
                  )}

                  {/* ── Pathway Market Intelligence Panel ── */}
                  <div
                    className={`rounded-xl border mb-4 p-4 animate-slideIn backdrop-blur-md shadow-lg ${
                      theme === "dark"
                        ? "bg-slate-900/60 border-white/10 shadow-black/40"
                        : "bg-white/80 border-gray-200 shadow-gray-200/50"
                    }`}
                    style={{ animationDelay: "0.2s" }}
                  >
                    <div className="flex items-center gap-2 mb-3">
                      <Sparkles className={`w-4 h-4 ${theme === "dark" ? "text-amber-400" : "text-amber-500"}`} />
                      <p className={`text-[10px] font-bold uppercase tracking-widest ${
                        theme === "dark" ? "text-slate-300" : "text-gray-600"
                      }`}>Pathway Stream Intelligence</p>
                    </div>

                    <div className="grid grid-cols-2 xl:grid-cols-4 gap-3 mb-3">
                      {/* High-Impact Alerts */}
                      <div className={`p-3 rounded-xl border backdrop-blur-sm transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-rose-950/20 border-rose-500/20 shadow-inner shadow-rose-900/10" : "bg-rose-50/50 border-rose-200"
                      }`}>
                        <p className={`text-[9px] uppercase tracking-wider font-semibold mb-1 ${
                          theme === "dark" ? "text-rose-400" : "text-rose-600"
                        }`}>🔴 High-Impact Alerts</p>
                        <p className={`text-2xl font-bold leading-none ${
                          highImpactEvents.length > 0
                            ? theme === "dark" ? "text-rose-400" : "text-rose-600"
                            : theme === "dark" ? "text-slate-600" : "text-gray-300"
                        }`}>{highImpactEvents.length > 0 ? highImpactEvents.length : "—"}</p>
                        <p className={`text-[9px] mt-1 truncate ${theme === "dark" ? "text-rose-400/70" : "text-rose-600/70"}`}>
                          {highImpactEvents.length > 0
                            ? `${highImpactEvents[0]?.ticker || highImpactEvents[0]?.theme || "—"}`
                            : "stream warming up"}
                        </p>
                      </div>

                      {/* Tickers Under Risk */}
                      <div className={`p-3 rounded-xl border backdrop-blur-sm transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-amber-950/20 border-amber-500/20 shadow-inner shadow-amber-900/10" : "bg-amber-50/50 border-amber-200"
                      }`}>
                        <p className={`text-[9px] uppercase tracking-wider font-semibold mb-1 ${
                          theme === "dark" ? "text-amber-400" : "text-amber-600"
                        }`}>⚠️ Tickers at Risk</p>
                        <p className={`text-2xl font-bold leading-none ${
                          companyRisk.length > 0
                            ? theme === "dark" ? "text-amber-400" : "text-amber-600"
                            : theme === "dark" ? "text-slate-600" : "text-gray-300"
                        }`}>{companyRisk.length > 0 ? companyRisk.length : "—"}</p>
                        <p className={`text-[9px] mt-1 truncate ${theme === "dark" ? "text-amber-400/70" : "text-amber-600/70"}`}>
                          {companyRisk.length > 0
                            ? `${companyRisk[0]?.ticker || "—"} · ${((companyRisk[0]?.risk_score || 0) * 100).toFixed(0)}%`
                            : "computing..."}
                        </p>
                      </div>

                      {/* Top Macro Theme */}
                      <div className={`p-3 rounded-xl border backdrop-blur-sm transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-indigo-950/20 border-indigo-500/20 shadow-inner shadow-indigo-900/10" : "bg-indigo-50/50 border-indigo-200"
                      }`}>
                        <p className={`text-[9px] uppercase tracking-wider font-semibold mb-1 ${
                          theme === "dark" ? "text-indigo-400" : "text-indigo-600"
                        }`}>🌐 Top Macro Theme</p>
                        <p className={`text-sm font-bold truncate leading-none ${
                          macroTrends.length > 0
                            ? theme === "dark" ? "text-indigo-300" : "text-indigo-700"
                            : theme === "dark" ? "text-slate-600" : "text-gray-300"
                        }`}>{macroTrends.length > 0 ? (macroTrends[0]?.theme || "—") : "—"}</p>
                        <p className={`text-[9px] mt-1 truncate ${theme === "dark" ? "text-indigo-400/70" : "text-indigo-600/70"}`}>
                          {macroTrends.length > 0
                            ? `Risk: ${((macroTrends[0]?.risk_score || 0) * 100).toFixed(0)}%`
                            : "embeddings running"}
                        </p>
                      </div>

                      {/* Article Breakdown */}
                      <div className={`p-3 rounded-xl border backdrop-blur-sm transition-all hover:scale-[1.02] ${
                        theme === "dark" ? "bg-slate-800/40 border-white/5 shadow-inner shadow-black/20" : "bg-white/80 border-gray-200"
                      }`}>
                        <p className={`text-[9px] uppercase tracking-wider font-semibold mb-1 ${
                          theme === "dark" ? "text-slate-400" : "text-gray-500"
                        }`}>📰 Ingested Articles</p>
                        <p className={`text-2xl font-bold leading-none ${
                          theme === "dark" ? "text-emerald-400" : "text-emerald-600"
                        }`}>{news.length > 0 ? news.length : analytics?.news?.total || "—"}</p>
                        <p className={`text-[9px] mt-1 truncate ${theme === "dark" ? "text-slate-500" : "text-gray-400"}`}>
                          {news.filter(n => n.classification === "company").length}co ·{" "}
                          {news.filter(n => n.classification === "macro").length}mac
                        </p>
                      </div>
                    </div>

                    {/* Live event list — only when Pathway has data */}
                    {highImpactEvents.length > 0 && (
                      <div className={`rounded-lg border p-3 mt-2 ${
                        theme === "dark" ? "bg-rose-950/10 border-rose-500/10" : "bg-rose-50/40 border-rose-100"
                      }`}>
                        <p className={`text-[9px] font-bold uppercase tracking-wider mb-2 flex items-center gap-1.5 ${
                          theme === "dark" ? "text-rose-400" : "text-rose-500"
                        }`}>
                          <Activity className="w-3 h-3 animate-pulse" /> Active Stream Alerts
                        </p>
                        <div className="space-y-1.5 max-h-32 overflow-y-auto custom-scrollbar pr-1">
                          {highImpactEvents.slice(0, 5).map((evt, i) => (
                            <div key={i} className={`flex items-center justify-between gap-3 p-1.5 rounded ${theme === "dark" ? "hover:bg-white/5" : "hover:bg-black/5"}`}>
                              <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded border ${
                                theme === "dark" ? "bg-rose-500/10 text-rose-300 border-rose-500/20" : "bg-rose-100 text-rose-700 border-rose-200"
                              }`}>
                                {evt.ticker || evt.theme || "MACRO"}
                              </span>
                              <div className="flex gap-3">
                                <span className={`text-[10px] font-semibold ${theme === "dark" ? "text-amber-400" : "text-amber-600"}`}>
                                  Risk {((evt.risk_score || 0) * 100).toFixed(0)}%
                                </span>
                                <span className={`text-[10px] font-semibold ${theme === "dark" ? "text-slate-400" : "text-gray-500"}`}>
                                  Conf {((evt.confidence || 0) * 100).toFixed(0)}%
                                </span>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Companies Grid - Scrollable */}
                <div
                  className="flex-1 overflow-y-auto pr-2 custom-scrollbar"
                  style={{ maxHeight: "calc(100vh - 20rem)" }}
                >
                  {watchlist.length === 0 ? (
                    <div
                      className={`flex flex-col items-center justify-center h-64 ${
                        theme === "dark" ? "text-slate-500" : "text-slate-400"
                      }`}
                    >
                      <p className="text-lg">Your watchlist is empty.</p>
                      <p className="text-sm mt-2">
                        Search for companies above to add them.
                      </p>
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 gap-4">
                      {watchlist.map((company, idx) => (
                        <Link
                          key={company.id}
                          to={`/report/${company.id}`}
                          className={`group relative overflow-hidden ${
                            theme === "dark"
                              ? "bg-gradient-to-br from-slate-900/90 via-slate-800/90 to-slate-900/90 border-green-500/30"
                              : "bg-white border-gray-200"
                          } backdrop-blur-xl rounded-xl shadow-xl hover:shadow-green-500/40 transition-all duration-500 p-4 border hover:border-green-500 animate-slideIn hover-lift`}
                          style={{ animationDelay: `${0.2 + idx * 0.1}s` }}
                        >
                          {/* Animated gradient overlay */}
                          <div className="absolute inset-0 bg-gradient-to-br from-green-500/0 via-emerald-500/0 to-green-500/0 group-hover:from-green-500/10 group-hover:via-emerald-500/5 group-hover:to-green-500/10 transition-all duration-500"></div>

                          {/* Shimmer effect */}
                          <div className="absolute inset-0 opacity-0 group-hover:opacity-100 transition-opacity duration-500">
                            <div className="absolute inset-0 bg-gradient-to-r from-transparent via-green-400/10 to-transparent translate-x-[-100%] group-hover:translate-x-[100%] transition-transform duration-1000"></div>
                          </div>
                          <div className="flex justify-between items-start mb-3 relative z-10">
                            <div className="flex-1">
                              <h3
                                className={`text-lg font-bold ${
                                  theme === "dark"
                                    ? "text-green-300"
                                    : "text-green-700"
                                } group-hover:text-green-500 transition-all duration-300`}
                              >
                                {company.name}
                              </h3>
                              <p
                                className={`text-xs ${
                                  theme === "dark"
                                    ? "text-slate-400"
                                    : "text-slate-600"
                                } transition-colors duration-300`}
                              >
                                {company.industry}
                              </p>
                            </div>
                            <div className="flex items-center space-x-2">
                              <span className="bg-gradient-to-r from-green-600 via-emerald-600 to-green-600 text-white px-3 py-1 rounded-full text-xs font-bold shadow-lg shadow-green-500/40 group-hover:shadow-green-500/60 transition-all duration-300 group-hover:scale-105">
                                {company.id}
                              </span>
                              <button
                                onClick={(e) =>
                                  removeFromWatchlist(e, company.id)
                                }
                                className={`p-1.5 rounded-full ${
                                  theme === "dark"
                                    ? "hover:bg-red-500/20 text-slate-400 hover:text-red-400"
                                    : "hover:bg-red-100 text-slate-400 hover:text-red-600"
                                } transition-all duration-300 z-20`}
                                title="Remove from watchlist"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </div>
                          </div>

                          <div className="grid grid-cols-2 gap-3 mb-3 relative z-10">
                            <div
                              className={`p-2.5 rounded-lg ${
                                theme === "dark"
                                  ? "bg-slate-800/40 border-slate-700/50"
                                  : "bg-gray-50 border-gray-200"
                              } border group-hover:border-green-500/40 transition-all duration-300`}
                            >
                              <p
                                className={`text-xs ${
                                  theme === "dark"
                                    ? "text-slate-500"
                                    : "text-slate-600"
                                } mb-0.5 uppercase tracking-wider font-semibold`}
                              >
                                Stock Price
                              </p>
                              <p
                                className={`text-xl font-bold ${
                                  theme === "dark"
                                    ? "text-slate-200"
                                    : "text-slate-800"
                                } group-hover:text-green-600 transition-colors duration-300`}
                              >
                                $
                                {(
                                  company.stock_price ||
                                  company.price ||
                                  0
                                ).toFixed(2)}
                              </p>
                            </div>
                            <div
                              className={`p-2.5 rounded-lg ${
                                theme === "dark"
                                  ? "bg-slate-800/40 border-slate-700/50"
                                  : "bg-gray-50 border-gray-200"
                              } border group-hover:border-green-500/40 transition-all duration-300`}
                            >
                              <p
                                className={`text-xs ${
                                  theme === "dark"
                                    ? "text-slate-500"
                                    : "text-slate-600"
                                } mb-0.5 uppercase tracking-wider font-semibold`}
                              >
                                GII Score
                              </p>
                              <div className="flex items-center space-x-2">
                                <p
                                  className={`text-xl font-bold ${
                                    theme === "dark"
                                      ? "text-green-400"
                                      : "text-green-600"
                                  } transition-all duration-300`}
                                >
                                  {company.gii_score}
                                </p>
                                <span
                                  className={`text-xs ${
                                    theme === "dark"
                                      ? "bg-green-500/20 text-green-300 border-green-500/40"
                                      : "bg-green-100 text-green-700 border-green-300"
                                  } px-2 py-0.5 rounded-md border font-semibold`}
                                >
                                  {company.esg_rating}
                                </span>
                              </div>
                            </div>
                          </div>

                          <div className="mt-3 relative z-10">
                            <p
                              className={`text-xs ${
                                theme === "dark"
                                  ? "text-slate-500"
                                  : "text-slate-600"
                              } line-clamp-2 transition-colors duration-300 leading-relaxed`}
                            >
                              {company.sustainability_update}
                            </p>
                          </div>
                        </Link>
                      ))}
                    </div>
                  )}
                </div>

                {/* Market Intelligence Section (Phase 2) */}
                <div className="mt-8 animate-slideIn">
                  <h2 className={`text-xl font-bold mb-6 flex items-center gap-2 ${theme === "dark" ? "text-white" : "text-gray-900"}`}>
                    <Sparkles className="w-5 h-5 text-green-500" /> Market Intelligence
                  </h2>
                  <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                    {/* Company Risk */}
                    <div className={`p-5 rounded-xl border backdrop-blur-md ${theme === "dark" ? "bg-slate-900/60 border-white/10 shadow-lg shadow-black/40" : "bg-white/80 border-gray-200 shadow-md"}`}>
                      <h3 className={`font-semibold mb-4 flex items-center gap-2 ${theme === "dark" ? "text-teal-400" : "text-teal-700"}`}>
                        <Activity className="w-4 h-4" /> Company Risk
                      </h3>
                      <div className="space-y-3 max-h-[300px] overflow-y-auto custom-scrollbar pr-2">
                        {companyRisk && companyRisk.length > 0 ? (
                          companyRisk.map((risk, idx) => (
                            <div key={idx} className={`p-4 rounded-xl border backdrop-blur-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-lg ${theme === "dark" ? "bg-slate-800/50 border-white/5 hover:border-teal-500/30 hover:bg-slate-800/80" : "bg-gray-50/50 border-gray-100 hover:border-teal-300 hover:bg-white"}`}>
                              <div className="flex justify-between items-start mb-4">
                                <div className="flex flex-col">
                                  <span className={`font-bold text-lg leading-none ${theme === "dark" ? "text-slate-100" : "text-slate-800"}`}>{risk.ticker}</span>
                                  <span className={`text-[10px] mt-1 font-semibold uppercase tracking-wider ${risk.change_percent < 0 ? 'text-rose-400' : 'text-emerald-400'}`}>
                                    {risk.change_percent ? `${risk.change_percent > 0 ? '+' : ''}${risk.change_percent}%` : 'N/A'}
                                  </span>
                                </div>
                                <span className={`text-xs font-bold px-2 py-1 rounded-full border ${risk.risk_score >= 0.7 ? "bg-rose-500/10 text-rose-400 border-rose-500/20" : risk.risk_score >= 0.4 ? "bg-amber-500/10 text-amber-400 border-amber-500/20" : "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"}`}>
                                  Risk: {risk.risk_score}
                                </span>
                              </div>
                              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Conf</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{risk.confidence}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Rolling Sent</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{risk.rolling_sentiment}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Vol(1h/24h)</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{risk.articles_last_hour} / {risk.articles_last_24h || 0}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Velocity</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{risk.velocity}</span>
                                </div>
                                <div className="flex flex-col col-span-2 md:col-span-1">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Latency</span>
                                  <span className={`text-xs font-bold text-teal-400`}>{risk.pipeline_latency_ms ? `${risk.pipeline_latency_ms}ms` : 'N/A'}</span>
                                </div>
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className={`text-sm p-6 text-center rounded-xl border border-dashed backdrop-blur-sm ${theme === "dark" ? "bg-slate-800/30 text-slate-500 border-white/5" : "bg-gray-50/50 text-gray-400 border-gray-200"}`}>No company risk data available</div>
                        )}
                      </div>
                    </div>

                    {/* Macro Trends */}
                    <div className={`p-5 rounded-xl border backdrop-blur-md ${theme === "dark" ? "bg-slate-900/60 border-white/10 shadow-lg shadow-black/40" : "bg-white/80 border-gray-200 shadow-md"}`}>
                      <h3 className={`font-semibold mb-4 flex items-center gap-2 ${theme === "dark" ? "text-indigo-400" : "text-indigo-700"}`}>
                        <Globe className="w-4 h-4" /> Macro Trends
                      </h3>
                      <div className="space-y-3 max-h-[300px] overflow-y-auto custom-scrollbar pr-2">
                        {macroTrends && macroTrends.length > 0 ? (
                          macroTrends.map((trend, idx) => (
                            <div key={idx} className={`p-4 rounded-xl border backdrop-blur-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-lg ${theme === "dark" ? "bg-slate-800/50 border-white/5 hover:border-indigo-500/30 hover:bg-slate-800/80" : "bg-gray-50/50 border-gray-100 hover:border-indigo-300 hover:bg-white"}`}>
                              <div className="flex justify-between items-start mb-4">
                                <span className={`font-bold text-lg leading-none ${theme === "dark" ? "text-slate-100" : "text-slate-800"}`}>{trend.theme}</span>
                                <span className={`text-xs font-bold px-2 py-1 rounded-full border ${trend.risk_score >= 0.7 ? "bg-rose-500/10 text-rose-400 border-rose-500/20" : trend.risk_score >= 0.4 ? "bg-amber-500/10 text-amber-400 border-amber-500/20" : "bg-indigo-500/10 text-indigo-400 border-indigo-500/20"}`}>
                                  Risk: {trend.risk_score}
                                </span>
                              </div>
                              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Rolling Sent</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{trend.rolling_sentiment}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Conf</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{trend.confidence}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Vol(1h/24h)</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{trend.articles_last_hour} / {trend.articles_last_24h || 0}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Velocity</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>{trend.velocity}</span>
                                </div>
                                <div className="flex flex-col col-span-2 md:col-span-1">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-slate-500" : "text-slate-400"}`}>Latency</span>
                                  <span className={`text-xs font-bold text-indigo-400`}>{trend.pipeline_latency_ms ? `${trend.pipeline_latency_ms}ms` : 'N/A'}</span>
                                </div>
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className={`text-sm p-6 text-center rounded-xl border border-dashed backdrop-blur-sm ${theme === "dark" ? "bg-slate-800/30 text-slate-500 border-white/5" : "bg-gray-50/50 text-gray-400 border-gray-200"}`}>No macro trend data available</div>
                        )}
                      </div>
                    </div>

                    {/* High Impact Events */}
                    <div className={`xl:col-span-2 p-5 rounded-xl border backdrop-blur-md ${theme === "dark" ? "bg-rose-950/20 border-rose-500/20 shadow-lg shadow-rose-900/10" : "bg-rose-50/50 border-rose-200 shadow-md"}`}>
                      <h3 className={`font-semibold mb-4 text-rose-500 flex items-center gap-2`}>
                        <Activity className="w-5 h-5 animate-pulse" /> Live High Impact Events
                      </h3>
                      <div className="space-y-3 max-h-[300px] overflow-y-auto custom-scrollbar pr-2">
                        {highImpactEvents && highImpactEvents.length > 0 ? (
                          highImpactEvents.map((ev, idx) => (
                            <div key={idx} className={`p-4 rounded-xl border border-rose-500/30 backdrop-blur-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-lg ${theme === "dark" ? "bg-slate-900/60 hover:border-rose-400/50" : "bg-white/80 hover:border-rose-400"}`}>
                              <div className="flex flex-col md:flex-row justify-between items-start md:items-center mb-4 gap-2">
                                <div className="flex items-center gap-3">
                                  <span className={`px-2 py-1 rounded border text-[10px] font-bold uppercase tracking-widest ${ev.ticker ? "bg-blue-500/10 text-blue-400 border-blue-500/20" : "bg-fuchsia-500/10 text-fuchsia-400 border-fuchsia-500/20"}`}>
                                    {ev.ticker ? 'COMPANY' : 'MACRO'}
                                  </span>
                                  <span className="font-bold text-rose-500 text-lg">
                                    {ev.ticker || ev.theme}
                                  </span>
                                </div>
                                <span className="text-xs font-bold text-rose-400 bg-rose-500/10 px-3 py-1 rounded-full border border-rose-500/20">
                                  Critical Risk: {ev.risk_score}
                                </span>
                              </div>
                              <p className={`text-sm leading-relaxed mb-4 ${theme === "dark" ? "text-slate-300" : "text-slate-700"}`}>
                                {ev.ticker 
                                  ? `Detected high risk (${ev.risk_score}) with high confidence (${ev.confidence}). Rapid sentiment decline (${ev.rolling_sentiment}) in ${ev.articles_last_hour} articles.` 
                                  : `Macro theme '${ev.theme}' showing severe stress. Confidence: ${ev.confidence}.`}
                              </p>
                              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-rose-500/60" : "text-rose-400"}`}>Velocity</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-rose-400" : "text-rose-600"}`}>{ev.velocity}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-rose-500/60" : "text-rose-400"}`}>Sentiment</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-rose-400" : "text-rose-600"}`}>{ev.rolling_sentiment}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-rose-500/60" : "text-rose-400"}`}>Vol(1h/24h)</span>
                                  <span className={`text-xs font-bold ${theme === "dark" ? "text-rose-400" : "text-rose-600"}`}>{ev.article_count || ev.articles_last_hour || 0} / {ev.articles_last_24h || 0}</span>
                                </div>
                                <div className="flex flex-col">
                                  <span className={`text-[9px] uppercase tracking-wider font-semibold mb-0.5 ${theme === "dark" ? "text-rose-500/60" : "text-rose-400"}`}>Latency</span>
                                  <span className={`text-xs font-bold text-rose-400`}>{ev.pipeline_latency_ms ? `${ev.pipeline_latency_ms}ms` : 'N/A'}</span>
                                </div>
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className={`text-sm p-6 text-center rounded-xl border border-dashed backdrop-blur-sm ${theme === "dark" ? "bg-slate-800/30 text-rose-500/50 border-rose-500/20" : "bg-rose-50/50 text-rose-400/70 border-rose-200"}`}>No active high impact events.</div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              </main>

              {/* Right Column - Live News */}
              <aside
                className="w-full lg:w-auto animate-slideIn"
                style={{ animationDelay: "0.3s" }}
              >
                <div
                  className={`${
                    theme === "dark"
                      ? "bg-gradient-to-br from-slate-900/95 via-slate-800/95 to-slate-900/95 border-green-500/30"
                      : "bg-white border-gray-200"
                  } backdrop-blur-xl rounded-2xl shadow-xl p-6 border`}
                >
                  <div className="flex items-center justify-between mb-4">
                    <h2
                      className={`text-xl font-bold ${
                        theme === "dark"
                          ? "bg-gradient-to-r from-green-400 to-emerald-400 bg-clip-text text-transparent"
                          : "text-green-700"
                      }`}
                    >
                      Live News Feed
                    </h2>
                    <span className="flex h-3 w-3 relative">
                      <span className="animate-ping absolute inline-flex h-3 w-3 rounded-full bg-green-400 opacity-75"></span>
                      <span className="relative inline-flex rounded-full h-3 w-3 bg-green-500 shadow-lg shadow-green-500/50"></span>
                    </span>
                  </div>

                  <div className="space-y-4 max-h-[calc(100vh-16rem)] overflow-y-auto pr-2 scrollbar-thin scrollbar-thumb-green-500/50 scrollbar-track-transparent">
                    {Array.isArray(news) &&
                      news.map((article, idx) => (
                        <a
                          key={`${article.id || article.guid || "news"}-${idx}`}
                          href={article.link || article.url || "#"}
                          target="_blank"
                          rel="noopener noreferrer"
                          className={`group relative p-4 ${
                            theme === "dark"
                              ? "bg-slate-800/60 border-green-500/30"
                              : "bg-gray-50 border-gray-200"
                          } backdrop-blur-sm border rounded-xl hover:border-green-500 hover:shadow-lg hover:shadow-green-500/20 transition-all duration-300 cursor-pointer animate-slideIn overflow-hidden hover-lift block`}
                          style={{ animationDelay: `${0.4 + idx * 0.05}s` }}
                        >
                          {/* Hover shimmer effect */}
                          <div className="absolute inset-0 bg-gradient-to-r from-transparent via-green-400/5 to-transparent translate-x-[-100%] group-hover:translate-x-[100%] transition-transform duration-700"></div>

                          <div className="flex flex-wrap gap-2 mb-2 relative z-10">
                            {article.classification && (
                              <span className={`text-[10px] px-2 py-0.5 uppercase tracking-wider rounded-md border font-semibold ${theme === "dark" ? "bg-indigo-500/20 text-indigo-300 border-indigo-500/40" : "bg-indigo-100 text-indigo-700 border-indigo-300"}`}>
                                {article.classification}
                              </span>
                            )}
                            {article.ticker && (
                              <span className={`text-[10px] px-2 py-0.5 rounded-md border font-semibold ${theme === "dark" ? "bg-blue-500/20 text-blue-300 border-blue-500/40" : "bg-blue-100 text-blue-700 border-blue-300"}`}>
                                {article.ticker}
                              </span>
                            )}
                            {article.theme && (
                              <span className={`text-[10px] px-2 py-0.5 rounded-md border font-semibold ${theme === "dark" ? "bg-purple-500/20 text-purple-300 border-purple-500/40" : "bg-purple-100 text-purple-700 border-purple-300"}`}>
                                {article.theme}
                              </span>
                            )}
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded-md border font-semibold transition-all duration-300 ${
                                (article.sentiment === "Positive" || article.sentiment_score > 0)
                                  ? theme === "dark"
                                    ? "bg-green-500/20 text-green-300 border-green-500/40"
                                    : "bg-green-100 text-green-700 border-green-300"
                                  : (article.sentiment === "Negative" || article.sentiment_score < 0)
                                  ? theme === "dark"
                                    ? "bg-red-500/20 text-red-300 border-red-500/40"
                                    : "bg-red-100 text-red-700 border-red-300"
                                  : theme === "dark"
                                  ? "bg-slate-700/50 text-slate-300 border-slate-600/40"
                                  : "bg-gray-200 text-gray-700 border-gray-300"
                              }`}
                            >
                              {article.sentiment_score !== undefined ? `Sent: ${Number(article.sentiment_score).toFixed(2)}` : (article.sentiment || "Neutral")}
                            </span>
                            {article.pipeline_latency_ms && (
                              <span className={`text-[10px] px-2 py-0.5 rounded-md border font-semibold ${theme === "dark" ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40" : "bg-emerald-100 text-emerald-700 border-emerald-300"}`}>
                                Latency: {article.pipeline_latency_ms}ms
                              </span>
                            )}
                          </div>

                          <div className="flex items-start justify-between mb-2 relative z-10">
                            <span
                              className={`text-xs ${
                                theme === "dark"
                                  ? "text-slate-500"
                                  : "text-slate-600"
                              } transition-colors duration-300`}
                            >
                              {formatDate(
                                article.date ||
                                  article.published ||
                                  new Date().toISOString()
                              )}
                            </span>
                          </div>

                          <h4
                            className={`font-bold ${
                              theme === "dark"
                                ? "text-slate-200 group-hover:text-green-300"
                                : "text-slate-800 group-hover:text-green-700"
                            } mb-2 transition-colors duration-300 line-clamp-2 relative z-10`}
                          >
                            {stripHtml(article.title)}
                          </h4>

                          <p
                            className={`text-sm ${
                              theme === "dark"
                                ? "text-slate-400"
                                : "text-slate-600"
                            } mb-3 line-clamp-2 transition-colors duration-300 relative z-10`}
                          >
                            {stripHtml(article.summary)}
                          </p>

                          <div className="flex items-center justify-between text-xs relative z-10">
                            <span
                              className={`${
                                theme === "dark"
                                  ? "text-slate-500 group-hover:text-green-400"
                                  : "text-slate-600 group-hover:text-green-600"
                              } transition-colors duration-300 font-medium`}
                            >
                              {article.source}
                            </span>
                            <ExternalLink
                              className={`w-3.5 h-3.5 ${
                                theme === "dark"
                                  ? "text-green-400"
                                  : "text-green-600"
                              } group-hover:scale-110 transition-transform duration-300`}
                            />
                          </div>
                        </a>
                      ))}

                    {/* Empty state */}
                    {(!news || news.length === 0) && (
                      <div
                        className={`text-center p-8 ${
                          theme === "dark" ? "text-slate-400" : "text-gray-600"
                        }`}
                      >
                        <p className="text-lg">No news available</p>
                        <p className="text-sm mt-2">
                          Check back later for updates
                        </p>
                      </div>
                    )}
                  </div>
                </div>
              </aside>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export default Dashboard;
