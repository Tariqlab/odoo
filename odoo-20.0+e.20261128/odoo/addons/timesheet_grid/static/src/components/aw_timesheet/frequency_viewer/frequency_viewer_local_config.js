export class FrequencyViewerLocalConfig {
    constructor() {
        this.oldFreqKey = "aw_timesheet_frequency";
        this.freqKey = "aw_timesheet_suggestion_project_matching";
        this.matches = this.loadMatching();
        this.missingMatches = new Set();
        this.addedMatches = new Set();
        this.migrate();
    }

    /**
     * Skip the matchings whose timesheet, or whose task, ticket or project, is not found
     * anymore (deleted, archived, or of a company that is not selected), or whose task or
     * ticket is not in their project anymore, then compute the scores. They are kept, so that
     * they count again if found again (e.g. company selected again), and they are forgotten
     * after 30 days like the others.
     */
    async load(orm) {
        const timesheetIds = new Set();
        const idsByModel = {};
        for (const match of this.matches) {
            if (match.timesheetId) {
                timesheetIds.add(match.timesheetId);
            }
            const [model, id] = this.getMatchTarget(match.data);
            if (model) {
                (idsByModel[model] ??= new Set()).add(id);
            }
        }
        const [foundTimesheetIds, targets] = await Promise.all([
            timesheetIds.size
                ? orm.search("account.analytic.line", [["id", "in", [...timesheetIds]]])
                : [],
            Object.keys(idsByModel).length
                ? orm.call("account.analytic.line", "resolve_assistant_models_targets", [
                      Object.fromEntries(
                          Object.entries(idsByModel).map(([model, ids]) => [model, [...ids]])
                      ),
                  ])
                : {},
        ]);
        const foundTimesheetIdsSet = new Set(foundTimesheetIds);
        this.missingMatches = new Set(
            this.matches.filter((match) => {
                if (match.timesheetId && !foundTimesheetIdsSet.has(match.timesheetId)) {
                    return true;
                }
                const [model, id] = this.getMatchTarget(match.data);
                return model && targets[model]?.[id]?.project_id !== match.data.project_id;
            })
        );
        void this.scores;
        this.saveMatching(this.matches);
    }

    /**
     * The record to check for a learned matching: its task or its ticket, as the project comes
     * from them, and as they can move to another project, else its project.
     *
     * @returns {[string, number] | []} the model and the id of the record
     */
    getMatchTarget(data) {
        if (data.task_id) {
            return ["project.task", data.task_id];
        }
        if (data.project_id) {
            return ["project.project", data.project_id];
        }
        return [];
    }

    isMissing(match) {
        return this.missingMatches.has(match);
    }

    migrate() {
        const oldFreqStr = localStorage.getItem(this.oldFreqKey);
        if (oldFreqStr) {
            const oldFreq = JSON.parse(oldFreqStr);
            const now = new Date().toISOString();

            for (const [suggestion, dataMap] of Object.entries(oldFreq)) {
                for (const [jsonParams, count] of Object.entries(dataMap)) {
                    const data = JSON.parse(jsonParams);
                    for (let i = 0; i < count; i++) {
                        this.matches.push({
                            suggestion,
                            data,
                            datetime: now,
                        });
                    }
                }
            }
            this.saveMatching(this.matches);
            localStorage.removeItem(this.oldFreqKey);
        }
    }

    loadMatching() {
        return JSON.parse(localStorage.getItem(this.freqKey) || "[]");
    }

    saveMatching(matches) {
        localStorage.setItem(this.freqKey, JSON.stringify(matches));
    }

    /**
     * The added matching only counts once the matchings are applied again (next load of the
     * suggestions), so that taking rows does not change the other ones.
     *
     * @returns {Object} the added matching, to be able to forget it (see `removeMatchings`)
     */
    addMatching(suggestion, data, timesheetId = false) {
        const match = {
            suggestion,
            data,
            datetime: new Date().toISOString(),
            ...(timesheetId && { timesheetId }),
        };
        this.matches.push(match);
        this.addedMatches.add(match);
        this.saveMatching(this.matches);
        return match;
    }

    /**
     * Forget the given matchings (e.g. when undoing the merge that added them), the scores are
     * computed again without them, and still without the matchings added since the last load.
     */
    removeMatchings(matches) {
        this.matches = this.matches.filter((match) => !matches.includes(match));
        this._scores = null;
        this.saveMatching(this.matches);
    }

    applyAddedMatchings() {
        this.addedMatches.clear();
        this._scores = null;
    }

    /**
     * Forget the matchings learned for the rows of the given timesheet (e.g. deleted).
     *
     * @returns {boolean} whether some of them counted, so that the suggestions change
     */
    removeTimesheetMatching(timesheetId) {
        const matches = this.matches.filter((match) => match.timesheetId === timesheetId);
        this.removeMatchings(matches);
        return matches.some((match) => !this.addedMatches.has(match) && !this.isMissing(match));
    }

    get scores() {
        if (this._scores) {
            return this._scores;
        }
        const computedScores = {};
        const now = new Date();
        const HALF_LIFE_DAYS = 7;
        const MS_PER_DAY = 1000 * 60 * 60 * 24;
        const CUTOFF_DAYS = 30;
        const suggestionGroups = {};
        for (const match of this.matches) {
            const normalizedSuggestion = (match.suggestion || "").trim().toLowerCase();
            if (!suggestionGroups[normalizedSuggestion]) {
                suggestionGroups[normalizedSuggestion] = [];
            }
            suggestionGroups[normalizedSuggestion].push(match);
        }
        const recentMatches = [];
        for (const [normSuggestion, group] of Object.entries(suggestionGroups)) {
            group.sort((a, b) => new Date(b.datetime) - new Date(a.datetime));
            computedScores[normSuggestion] = {};
            for (let index = 0; index < group.length; index++) {
                const match = group[index];
                const daysOld = Math.max(0, (now - new Date(match.datetime)) / MS_PER_DAY);
                if (daysOld <= CUTOFF_DAYS || index === 0) {
                    recentMatches.push(match);
                    if (this.isMissing(match) || this.addedMatches.has(match)) {
                        continue;
                    }
                    const weight = Math.pow(0.5, daysOld / HALF_LIFE_DAYS);
                    const key = JSON.stringify(match.data);
                    computedScores[normSuggestion][key] =
                        (computedScores[normSuggestion][key] || 0) + weight;
                } else {
                    break;
                }
            }
        }
        recentMatches.sort((a, b) => new Date(a.datetime) - new Date(b.datetime));
        this.matches = recentMatches;
        this._scores = computedScores;
        return computedScores;
    }

    getDominantSuggestion(name) {
        if (!name) {
            return false;
        }
        const normalizedSuggestion = name.trim().toLowerCase();
        const suggestionScores = this.scores[normalizedSuggestion];
        if (!suggestionScores) {
            return false;
        }

        const entries = Object.entries(suggestionScores).map(([jsonKey, score]) => ({
            ...JSON.parse(jsonKey),
            score,
        }));

        const totalScore = entries.reduce((acc, e) => acc + e.score, 0);
        // 1. Check for dominant overall config
        entries.sort((a, b) => b.score - a.score);
        if (entries.length > 0 && entries[0].score * 2 > totalScore) {
            return entries[0];
        }

        // 2. No dominant overall config, check for dominant project
        const projectScores = entries.reduce((acc, entry) => {
            if (entry.project_id) {
                acc[entry.project_id] = (acc[entry.project_id] || 0) + entry.score;
            }
            return acc;
        }, {});

        const sortedProjects = Object.entries(projectScores).sort((a, b) => b[1] - a[1]);
        if (sortedProjects.length > 0) {
            const [bestProjectIdStr, bestProjectScore] = sortedProjects[0];
            const bestProjectId = parseInt(bestProjectIdStr);
            if (bestProjectScore * 2 > totalScore) {
                // Dominant project found, check for dominant task within it
                const taskScores = entries.reduce((acc, entry) => {
                    if (entry.project_id === bestProjectId && entry.task_id) {
                        acc[entry.task_id] = (acc[entry.task_id] || 0) + entry.score;
                    }
                    return acc;
                }, {});

                const sortedTasks = Object.entries(taskScores).sort((a, b) => b[1] - a[1]);
                if (sortedTasks.length > 0) {
                    const [bestTaskIdStr, bestTaskScore] = sortedTasks[0];
                    if (bestTaskScore * 2 > bestProjectScore) {
                        return { project_id: bestProjectId, task_id: parseInt(bestTaskIdStr) };
                    }
                }
                return { project_id: bestProjectId };
            }
        }

        return false;
    }
}
